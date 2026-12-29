import copy
import unittest
from typing import Any

from pydantic import ValidationError

from life_associations import Association, eligible, evidence_state, preference


def _memory_row(
    content: str,
    scope: str,
    *,
    source: str = "user",
    status: str = "confirmed",
    kind: str = "preference",
    row_domain: str = "memory",
) -> dict[str, Any]:
    details = {
        "kind": kind,
        "content": content,
        "source": source,
        "status": status,
        "scope": scope,
    }
    category = kind if status == "confirmed" else status
    return {"domain": row_domain, "category": category, "details": details}


class TestAssociationModel(unittest.TestCase):
    def test_valid_defaults(self) -> None:
        assoc = Association(left="late_sleep", right="late_arrival", situation="study")
        self.assertEqual(assoc.supports, [])
        self.assertEqual(assoc.counterexamples, [])
        self.assertEqual(assoc.attitude, "neutral")
        self.assertFalse(assoc.expired)

    def test_strict_and_extra_forbid(self) -> None:
        invalid_cases: list[dict[str, Any]] = [
            {"left": "a", "right": "b", "situation": "s", "extra_field": "x"},
            {"left": 123, "right": "b", "situation": "s"},
            {"left": "a", "right": "b", "situation": "s", "expired": 1},
            {"left": "a", "right": "b", "situation": "s", "expired": "false"},
            {"left": "a", "right": "b", "situation": "s", "supports": ("obs-1",)},
            {"left": "a", "right": "b", "situation": "s", "supports": [1]},
            {"left": "a", "right": "b", "situation": "s", "attitude": "unknown"},
            {"left": "   ", "right": "b", "situation": "s"},
            {"left": "a", "right": "b", "situation": "s", "supports": [" "]},
        ]
        for payload in invalid_cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ValidationError):
                    Association(**payload)


class TestEvidenceAndEligibility(unittest.TestCase):
    def test_general_clue_not_eligible(self) -> None:
        assoc = Association(left="late_sleep", right="late_arrival", situation="study")
        self.assertEqual(evidence_state(assoc), "general")
        self.assertFalse(eligible(assoc))

    def test_duplicate_citations_and_acceptance_do_not_upgrade(self) -> None:
        repeated = Association(
            left="late_sleep",
            right="late_arrival",
            situation="study",
            supports=["r1", "r1", " r1 "],
            attitude="accepted",
        )
        self.assertEqual(evidence_state(repeated), "unverified")
        self.assertFalse(eligible(repeated))

        accepted_clue = Association(
            left="late_sleep",
            right="late_arrival",
            situation="study",
            attitude="accepted",
        )
        self.assertEqual(evidence_state(accepted_clue), "general")
        self.assertFalse(eligible(accepted_clue))

    def test_multiple_independent_supports_eligible(self) -> None:
        neutral = Association(
            left="late_sleep",
            right="late_arrival",
            situation="study",
            supports=["r1", "r2"],
        )
        self.assertEqual(evidence_state(neutral), "supported")
        self.assertTrue(eligible(neutral))

        accepted = Association(
            left="late_sleep",
            right="late_arrival",
            situation="study",
            supports=["r1", "r2"],
            attitude="accepted",
        )
        self.assertEqual(evidence_state(accepted), "supported")
        self.assertTrue(eligible(accepted))

    def test_counterexamples_mark_contested(self) -> None:
        contested = Association(
            left="phone_use",
            right="poor_sleep",
            situation="night",
            supports=["r1", "r2"],
            counterexamples=["c1"],
        )
        self.assertEqual(evidence_state(contested), "contested")
        self.assertFalse(eligible(contested))

        only_counter = Association(
            left="phone_use",
            right="poor_sleep",
            situation="night",
            counterexamples=["c1"],
        )
        self.assertEqual(evidence_state(only_counter), "contested")
        self.assertFalse(eligible(only_counter))

    def test_denied_and_expired_disabled(self) -> None:
        denied = Association(
            left="a",
            right="b",
            situation="s",
            supports=["r1", "r2"],
            attitude="denied",
        )
        self.assertEqual(evidence_state(denied), "denied")
        self.assertFalse(eligible(denied))

        expired = Association(
            left="a",
            right="b",
            situation="s",
            supports=["r1", "r2"],
            expired=True,
        )
        self.assertEqual(evidence_state(expired), "expired")
        self.assertFalse(eligible(expired))

        denied_and_expired = Association(
            left="a",
            right="b",
            situation="s",
            supports=["r1", "r2"],
            attitude="denied",
            expired=True,
        )
        self.assertEqual(evidence_state(denied_and_expired), "denied")
        self.assertFalse(eligible(denied_and_expired))


class TestPreference(unittest.TestCase):
    def test_current_choice_overrides_without_mutation(self) -> None:
        rows = [
            _memory_row("detailed", "study"),
            _memory_row("brief", "global"),
        ]
        snapshot = copy.deepcopy(rows)
        self.assertEqual(
            preference(rows, "study", "listen_only"),
            {"content": "listen_only", "source": "current"},
        )
        self.assertEqual(rows, snapshot)
        self.assertEqual(
            preference(rows, "study", "   "),
            {"content": "detailed", "source": "domain"},
        )

    def test_scope_and_recency_precedence(self) -> None:
        rows = [
            _memory_row("detailed", "global"),
            _memory_row("brief", "study"),
            _memory_row("old_study", "study"),
        ]
        self.assertEqual(
            preference(rows, "study", None),
            {"content": "brief", "source": "domain"},
        )
        self.assertEqual(
            preference(rows, "spending", None),
            {"content": "detailed", "source": "global"},
        )
        self.assertEqual(
            preference(rows, "global", None),
            {"content": "detailed", "source": "global"},
        )

    def test_inference_trials_restricted_to_low_risk(self) -> None:
        rows = [
            _memory_row("brief", "global", source="inference", status="pending"),
            _memory_row("detailed", "study", source="inference", status="pending"),
        ]
        self.assertEqual(
            preference(rows, "study", None),
            {"content": "detailed", "source": "trial"},
        )
        self.assertEqual(
            preference(rows, "spending", None),
            {"content": "brief", "source": "trial"},
        )

        high_risk = [
            _memory_row("no_reminders", "study", source="inference", status="pending"),
            _memory_row("auto_buy", "global", source="inference", status="pending"),
        ]
        self.assertIsNone(preference(high_risk, "study", None))

        confirmed_beats_trial = [
            _memory_row("brief", "study", source="inference", status="pending"),
            _memory_row("detailed", "global", source="user", status="confirmed"),
        ]
        self.assertEqual(
            preference(confirmed_beats_trial, "study", None),
            {"content": "detailed", "source": "global"},
        )

        pending_non_inference = [
            _memory_row("brief", "study", source="observation", status="pending"),
            _memory_row("detailed", "global", source="user", status="pending"),
        ]
        self.assertIsNone(preference(pending_non_inference, "study", None))

    def test_ignores_irrelevant_or_inactive_rows(self) -> None:
        rows = [
            _memory_row("brief", "study", row_domain="diary"),
            _memory_row("brief", "study", kind="instruction"),
            _memory_row("brief", "finance"),
            _memory_row("brief", "study", status="revoked"),
            _memory_row("brief", "global", status="archived"),
        ]
        self.assertIsNone(preference(rows, "study", None))
        self.assertIsNone(preference([], "study", None))


if __name__ == "__main__":
    unittest.main()
