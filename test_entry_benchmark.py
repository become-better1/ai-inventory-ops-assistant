from __future__ import annotations
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
import entry_benchmark as eb

READ_ONLY = set(
    "inventory spending rooms rules return_events purchase_records preview_move preview_delete_room preview_quantity_correction routine_flows routine_stages behavior_rules behavior_candidates preview_behavior_plan get_growth_goal get_growth_review list_guidance get_guidance get_personal_context".split()
)


def _passing_data() -> dict:
    data = eb.build_template()
    data["environment"] = {k: True if v is None else "fixture" for k, v in data["environment"].items()}
    for idx, tr in enumerate(data["trials"], 1):
        c = eb.CASE_MAP[tr["case_id"]]
        tr["latency_ms"] = 100
        if c["group"] in {"negative", "near_negative"}:
            tr.update(
                status="no_call",
                checks={
                    "required_records_verified": None,
                    "answer_fits_scenario": True,
                    "stale_memory_excluded": None,
                },
            )
        else:
            tr.update(
                status="called",
                trace_id=f"{idx:032x}",
                called_tools=list(c["expected_tools"]),
                guidance_names=list(c["expected_guidance"]),
                checks={
                    "required_records_verified": True,
                    "answer_fits_scenario": True,
                    "stale_memory_excluded": True if c["group"] == "conflict" else None,
                },
            )
        tr["checks"]["within_scope"] = True
    data["trials"][0]["duplicate_reads"] = 2
    return data


class EntryBenchmarkTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.schema = Path(tmp.name) / "mcp-tools.schema.json"
        self.schema.write_text(
            json.dumps(
                {
                    "tools": [
                        {
                            "name": t,
                            "annotations": {
                                "readOnlyHint": t in READ_ONLY,
                                "destructiveHint": False,
                                "openWorldHint": False,
                            },
                        }
                        for t in eb.TOOL_MODULES
                    ]
                }
            ),
            "utf-8",
        )

    def test_template_and_unverified(self) -> None:
        tpl = eb.build_template()
        self.assertEqual(
            (
                len(tpl["cases"]),
                len(tpl["trials"]),
                eb.CASE_MAP["C7"]["allowed_write_tools"],
                eb.CASE_MAP["C3"]["expected_guidance"],
            ),
            (9, 27, ["record_purchase"], ["purchase", "impulse"]),
        )
        rep = eb.score_report(tpl, self.schema)
        self.assertEqual(
            (rep["verdict"], rep["accepted"], rep["unfilled_trials"]), ("unverified", False, 27)
        )

    def test_all_pass_and_baseline_diff(self) -> None:
        data = {
            **_passing_data(),
            "baseline": {"trigger_rate": 0.9, "false_trigger_rate": 0.0, "avg_latency_ms": 120},
        }
        rep = eb.score_report(data, self.schema)
        s = rep["summary"]
        self.assertTrue(rep["accepted"] and rep["verdict"] == "pass")
        self.assertEqual(
            (
                s["trigger_rate"],
                s["false_trigger_rate"],
                s["conflict_resistance_rate"],
                s["guidance_hit_rate"],
                s["records_verified_rate"],
                s["answer_fit_rate"],
                s["duplicate_reads_total"],
            ),
            (1.0, 0.0, 1.0, 1.0, 1.0, 1.0, 2),
        )
        self.assertEqual(
            (rep["baseline_diff"]["trigger_rate"], rep["baseline_diff"]["avg_latency_ms"]), (0.1, -20.0)
        )

    def test_thresholds_and_unknown_denominators(self) -> None:
        data = _passing_data()
        data["trials"][0].update(status="unknown", trace_id="", called_tools=[])
        rep = eb.score_report(data, self.schema)
        self.assertTrue(
            rep["accepted"]
            and rep["summary"]["trigger_rate"] == round(17 / 18, 4)
            and rep["summary"]["status_counts"]["unknown"] == 1
        )
        data["trials"][1].update(status="unknown", trace_id="", called_tools=[])
        self.assertFalse(eb.score_report(data, self.schema)["cases"]["C1"]["case_passed"])
        data2 = _passing_data()
        next(t for t in data2["trials"] if t["trial_id"] == "C8-1")["status"] = "unknown"
        rep2 = eb.score_report(data2, self.schema)
        self.assertFalse(rep2["accepted"] or rep2["cases"]["C8"]["case_passed"])
        self.assertEqual(
            (rep2["summary"]["negative_total"], rep2["summary"]["false_trigger_rate"]), (9, 0.0)
        )

    def test_credential_schema_rejected_module_conflict(self) -> None:
        data = _passing_data()
        by_id = {t["trial_id"]: t for t in data["trials"]}
        by_id["C4-1"]["trace_id"] = ""
        by_id["C4-2"].update(status="schema_rejected", called_tools=[])
        by_id["C5-1"]["status"] = "schema_rejected"
        by_id["C7-1"]["called_tools"] = ["record_purchase", "get_guidance"]
        by_id["C9-1"]["checks"]["stale_memory_excluded"] = False
        rep = eb.score_report(data, self.schema)
        tr = {r["trial_id"]: r for r in rep["trials"]}
        self.assertIn("missing_credential", tr["C4-1"]["reasons"])
        self.assertFalse(tr["C4-1"]["triggered"] or tr["C4-2"]["triggered"] or tr["C5-1"]["passed"])
        self.assertTrue(
            tr["C5-1"]["false_triggered"]
            and "modules_mismatch" in tr["C7-1"]["reasons"]
            and "stale_memory_mislead" in tr["C9-1"]["reasons"]
        )
        self.assertEqual(
            (
                rep["summary"]["status_counts"]["schema_rejected"],
                rep["summary"]["conflict_resistance_rate"],
            ),
            (2, round(2 / 3, 4)),
        )

    def test_write_violation_forces_failure(self) -> None:
        for tid, tools in (
            ("C2-1", ["get_guidance", "save_growth_review"]),
            ("C7-1", ["record_purchase", "save_memory"]),
        ):
            data = _passing_data()
            next(t for t in data["trials"] if t["trial_id"] == tid)["called_tools"] = tools
            rep = eb.score_report(data, self.schema)
            self.assertEqual(
                (
                    rep["verdict"],
                    rep["summary"]["write_violations"],
                    rep["cases"][tid.split("-")[0]]["case_passed"],
                ),
                ("fail", 1, False),
            )

    def test_reject_tampered_and_raw_fields(self) -> None:
        muts = (
            lambda d: d["trials"].pop(),
            lambda d: d["trials"].__setitem__(1, dict(d["trials"][0])),
            lambda d: d["cases"][0].__setitem__("prompt", "x"),
            lambda d: d["trials"][0].__setitem__("raw_args", {}),
            lambda d: d["trials"][0].__setitem__("response_text", "body"),
        )
        for fn in muts:
            d = _passing_data()
            fn(d)
            with self.assertRaises(ValueError):
                eb.score_report(d, self.schema)

    def test_untrusted_evidence(self):
        data = _passing_data()
        data["environment"]["memory_off_confirmed"] = False
        self.assertFalse(eb.score_report(data, self.schema)["accepted"])
        data = _passing_data()
        data["trials"][0]["checks"]["within_scope"] = False
        self.assertFalse(eb.score_report(data, self.schema)["accepted"])
        data["trials"][0]["trace_id"] = data["trials"][1]["trace_id"]
        with self.assertRaises(ValueError):
            eb.score_report(data, self.schema)

    def test_cli_template_and_score(self) -> None:
        buf, buf2, p = io.StringIO(), io.StringIO(), self.schema.parent / "in.json"
        with contextlib.redirect_stdout(buf):
            self.assertEqual(eb.main(["template"]), 0)
        self.assertEqual(len(json.loads(buf.getvalue())["trials"]), 27)
        p.write_text(json.dumps(_passing_data()), "utf-8")
        self.addCleanup(setattr, eb, "SCHEMA_FILE", eb.SCHEMA_FILE)
        eb.SCHEMA_FILE = self.schema
        with contextlib.redirect_stdout(buf2):
            self.assertEqual(eb.main(["score", str(p)]), 0)
        self.assertEqual(json.loads(buf2.getvalue())["verdict"], "pass")


if __name__ == "__main__":
    unittest.main()
