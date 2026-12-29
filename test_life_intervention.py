import unittest

from pydantic import ValidationError

from life_intervention import (
    AUTHORIZED_DOMAINS,
    Gap,
    Intervention,
    decide,
    dedup_key,
    gap_action,
)


class TestModelsValidation(unittest.TestCase):
    def test_intervention_strict_and_extra_forbid(self) -> None:
        req = Intervention(
            mode="proactive",
            topic="commute",
            event_key="2026-12-29",
            kind="late_reminder",
            stage_confirmed=True,
            resistance=False,
            repeated_failure=True,
        )
        self.assertEqual(req.mode, "proactive")
        self.assertEqual(dedup_key(req), ("commute", "2026-12-29", "late_reminder"))

        with self.assertRaises(ValidationError):
            Intervention(mode="proactive", event_key="e1", kind="k1", unknown=1)  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            Intervention(mode="invalid", event_key="e1", kind="k1")  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            Intervention(mode="proactive", event_key="e1", kind="k1", stage_confirmed=1)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            Intervention(mode="proactive", event_key="e1", kind="k1", resistance="yes")  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            Intervention(mode="proactive", event_key="e1", kind="k1", repeated_failure=0)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            Intervention(mode="proactive", event_key="   ", kind="k1")

    def test_gap_strict_and_extra_forbid(self) -> None:
        gap = Gap(
            topic="sleep",
            missing_data="sleep_duration",
            relevant_sources=["review", "practice"],
            blocks_judgment=True,
            occurrences=2,
        )
        self.assertEqual(gap.occurrences, 2)

        with self.assertRaises(ValidationError):
            Gap(topic="sleep", missing_data="sleep_duration", extra_field=True)  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            Gap(topic="sleep", missing_data="sleep_duration", blocks_judgment=1)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            Gap(topic="sleep", missing_data="sleep_duration", occurrences="2")  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            Gap(topic="sleep", missing_data="sleep_duration", occurrences=True)
        with self.assertRaises(ValidationError):
            Gap(topic="sleep", missing_data="sleep_duration", occurrences=0)
        with self.assertRaises(ValidationError):
            Gap(topic="sleep", missing_data="sleep_duration", relevant_sources=("review",))  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            Gap(topic="sleep", missing_data="  ")


class TestDecidePolicy(unittest.TestCase):
    def test_listen_is_always_p0(self) -> None:
        req = Intervention(
            mode="listen",
            topic="late",
            event_key="2026-12-29",
            kind="mention",
            stage_confirmed=True,
            repeated_failure=True,
        )
        self.assertEqual(decide(req, muted=False, duplicate=False, eligible=True), "P0")
        self.assertEqual(decide(req, muted=True, duplicate=True, eligible=False), "P0")

    def test_mute_priority_and_explicit_does_not_unmute(self) -> None:
        proactive = Intervention(
            mode="proactive",
            topic="late",
            event_key="2026-12-29",
            kind="reminder",
            stage_confirmed=True,
            repeated_failure=True,
        )
        explicit = Intervention(
            mode="explicit",
            topic="late",
            event_key="2026-12-29",
            kind="question",
        )
        analyze = Intervention(
            mode="analyze",
            topic="late",
            event_key="2026-12-29",
            kind="review",
            stage_confirmed=True,
            repeated_failure=True,
        )

        self.assertEqual(decide(proactive, muted=True, duplicate=False, eligible=True), "P0")
        self.assertEqual(decide(analyze, muted=True, duplicate=False, eligible=True), "P0")
        self.assertEqual(decide(explicit, muted=True, duplicate=False, eligible=False), "P1")
        # Explicit answer does not lift mute on subsequent proactive triggers.
        self.assertEqual(decide(proactive, muted=True, duplicate=False, eligible=True), "P0")

    def test_proactive_strict_eligibility_and_dedup(self) -> None:
        base = Intervention(
            mode="proactive",
            topic="habit",
            event_key="2026-W52",
            kind="nudge",
        )
        self.assertEqual(decide(base, muted=False, duplicate=False, eligible=False), "P0")
        self.assertEqual(decide(base, muted=False, duplicate=True, eligible=True), "P0")
        self.assertEqual(decide(base, muted=True, duplicate=False, eligible=True), "P0")
        self.assertEqual(decide(base, muted=False, duplicate=False, eligible=True), "P1")

        unwilling = base.model_copy(update={"willing": False})
        self.assertEqual(decide(unwilling, muted=False, duplicate=False, eligible=True), "P0")

        confirmed_failed = base.model_copy(
            update={"stage_confirmed": True, "repeated_failure": True, "resistance": False}
        )
        self.assertEqual(decide(confirmed_failed, muted=False, duplicate=False, eligible=True), "P2")

        with_resistance = confirmed_failed.model_copy(update={"resistance": True})
        self.assertEqual(decide(with_resistance, muted=False, duplicate=False, eligible=True), "P1")

    def test_dedup_window_parallel_with_explicit_question(self) -> None:
        proactive_event = Intervention(
            mode="proactive",
            topic="late",
            event_key="2026-12-29",
            kind="reminder",
        )
        proactive_review = Intervention(
            mode="proactive",
            topic="late",
            event_key="2026-12-29",
            kind="reminder",
        )
        explicit = Intervention(
            mode="explicit",
            topic="late",
            event_key="2026-12-29",
            kind="reminder",
        )

        self.assertEqual(dedup_key(proactive_event), dedup_key(proactive_review))
        self.assertEqual(decide(proactive_event, muted=False, duplicate=False, eligible=True), "P1")
        self.assertEqual(decide(proactive_review, muted=False, duplicate=True, eligible=True), "P0")
        self.assertEqual(decide(explicit, muted=False, duplicate=True, eligible=False), "P1")

    def test_analyze_depth_escalation(self) -> None:
        light = Intervention(mode="analyze", topic="study", event_key="w1", kind="review")
        self.assertEqual(decide(light, muted=False, duplicate=False, eligible=False), "P1")

        moderate = light.model_copy(update={"resistance": True, "repeated_failure": True})
        self.assertEqual(decide(moderate, muted=False, duplicate=False, eligible=False), "P2")

        deep = light.model_copy(
            update={"stage_confirmed": True, "resistance": True, "repeated_failure": True}
        )
        self.assertEqual(decide(deep, muted=False, duplicate=False, eligible=False), "P3")

        unwilling = deep.model_copy(update={"willing": False})
        self.assertEqual(decide(unwilling, muted=False, duplicate=False, eligible=True), "P0")

    def test_decide_type_checks(self) -> None:
        req = Intervention(mode="explicit", event_key="e1", kind="q")
        with self.assertRaises(TypeError):
            decide(req, muted=1, duplicate=False, eligible=True)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            decide({}, muted=False, duplicate=False, eligible=True)  # type: ignore[arg-type]


class TestGapActionPolicy(unittest.TestCase):
    def test_authorized_domains_constant(self) -> None:
        self.assertEqual(
            AUTHORIZED_DOMAINS,
            frozenset({"inventory", "rules", "behavior", "growth", "practice", "review", "memory"}),
        )

    def test_sufficient_info_keeps_uncertainty_without_watch(self) -> None:
        gap = Gap(
            topic="study_efficiency",
            missing_data="watch_data",
            relevant_sources=["review", "practice", "watch"],
            blocks_judgment=False,
            occurrences=4,
        )
        res = gap_action(gap, {"review", "practice", "watch"})
        self.assertEqual(res["action"], "proceed_with_uncertainty")
        self.assertEqual(res["use_sources"], ["practice", "review"])
        self.assertTrue(res["keep_uncertainty"])
        self.assertFalse(res["request_supplement"])
        self.assertIsNone(res["supplement_target"])
        self.assertFalse(res["connect_device"])
        self.assertFalse(res["deploy"])
        self.assertIsNone(res["proposal"])

    def test_prioritizes_unchecked_authorized_sources(self) -> None:
        gap = Gap(
            topic="study_efficiency",
            missing_data="sleep_data",
            relevant_sources=["review", "memory", "practice"],
            used_sources=["review"],
            blocks_judgment=True,
            occurrences=3,
        )
        res = gap_action(gap, {"review", "memory"})
        self.assertEqual(res["action"], "use_authorized_sources")
        self.assertEqual(res["use_sources"], ["memory"])
        self.assertFalse(res["request_supplement"])
        self.assertFalse(res["connect_device"])
        self.assertFalse(res["deploy"])
        self.assertIsNone(res["proposal"])

    def test_single_blocking_gap_requests_key_supplement(self) -> None:
        gap = Gap(
            topic="sleep_recovery",
            missing_data="sleep_duration",
            relevant_sources=["review"],
            used_sources=["review"],
            blocks_judgment=True,
            occurrences=1,
        )
        res = gap_action(gap, {"review"})
        self.assertEqual(res["action"], "request_supplement")
        self.assertEqual(res["use_sources"], ["review"])
        self.assertTrue(res["request_supplement"])
        self.assertEqual(res["supplement_target"], "sleep_duration")
        self.assertFalse(res["connect_device"])
        self.assertFalse(res["deploy"])
        self.assertIsNone(res["proposal"])

    def test_repeated_blocking_gap_creates_review_proposal(self) -> None:
        gap = Gap(
            topic="sleep_recovery",
            missing_data="sleep_data",
            relevant_sources=["review", "behavior", "watch"],
            used_sources=["review", "behavior"],
            blocks_judgment=True,
            occurrences=3,
            proposal_authorized=True,
            benefit="量化睡眠与白天状态关系",
            required_permission="允许手动记录每日入睡和起床时间",
            acceptance_criteria="连续两周复盘可评估睡眠调整效果",
        )
        res = gap_action(gap, {"review", "behavior", "watch"})
        self.assertEqual(res["action"], "propose_review")
        self.assertEqual(res["use_sources"], ["behavior", "review"])
        self.assertFalse(res["request_supplement"])
        self.assertFalse(res["connect_device"])
        self.assertFalse(res["deploy"])

        proposal = res["proposal"]
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal["status"], "pending_review")
        self.assertEqual(proposal["sources"], ["behavior", "review"])
        self.assertEqual(proposal["benefit"], "量化睡眠与白天状态关系")
        self.assertEqual(proposal["required_permission"], "允许手动记录每日入睡和起床时间")
        self.assertEqual(proposal["acceptance_criteria"], "连续两周复盘可评估睡眠调整效果")
        self.assertFalse(proposal["connect_device"])
        self.assertFalse(proposal["deploy"])

    def test_repeated_gap_default_proposal_fields_and_authorization_gate(self) -> None:
        gap = Gap(
            topic="sleep_recovery",
            missing_data="sleep_data",
            relevant_sources=["review"],
            blocks_judgment=True,
            occurrences=2,
            used_sources=["review"],
            proposal_authorized=True,
        )
        res = gap_action(gap, {"review"})
        self.assertEqual(res["action"], "propose_review")
        self.assertTrue(res["proposal"]["benefit"])
        self.assertTrue(res["proposal"]["required_permission"])
        self.assertTrue(res["proposal"]["acceptance_criteria"])

        no_auth = gap_action(gap, set())
        self.assertEqual(no_auth["action"], "await_authorization")
        self.assertIsNone(no_auth["proposal"])

        non_domain = gap_action(gap, {"watch"})
        self.assertEqual(non_domain["action"], "await_authorization")
        self.assertIsNone(non_domain["proposal"])

        denied = gap.model_copy(update={"proposal_authorized": False})
        denied_res = gap_action(denied, {"review"})
        self.assertEqual(denied_res["action"], "await_authorization")
        self.assertIsNone(denied_res["proposal"])

    def test_gap_action_type_checks(self) -> None:
        gap = Gap(topic="sleep", missing_data="sleep_data")
        with self.assertRaises(TypeError):
            gap_action(gap, ["review"])  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            gap_action(gap, {123})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            gap_action({}, {"review"})  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
