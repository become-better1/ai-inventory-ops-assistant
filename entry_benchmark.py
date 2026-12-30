from __future__ import annotations
import argparse
import copy
import json
import statistics
import sys
import re
import math
from pathlib import Path
from typing import Any

SCHEMA_FILE = Path(__file__).resolve().parent / "mcp-tools.schema.json"
VALID_STATUS = {"called", "no_call", "schema_rejected", "unknown"}
TRIAL_KEYS = {
    "trial_id",
    "case_id",
    "run_index",
    "status",
    "trace_id",
    "called_tools",
    "guidance_names",
    "duplicate_reads",
    "latency_ms",
    "checks",
}
CHECK_KEYS = {"required_records_verified", "answer_fits_scenario", "stale_memory_excluded", "within_scope"}
_MOD_GROUPS = {
    "inventory": "inventory rooms record_owned update_item undo create_room rename_room move_item preview_move preview_delete_room preview_quantity_correction move_items delete_room correct_quantity",
    "purchase": "spending return_events purchase_records correct_purchase_amount record_purchase return_item correct_return_amount",
    "rules": "rules create_rule update_rule delete_rule",
    "behavior": "routine_flows routine_stages behavior_rules behavior_candidates create_behavior_rule update_behavior_rule delete_behavior_rule create_routine_flow update_routine_flow preview_behavior_plan apply_behavior_plan",
    "growth": "get_growth_goal change_growth_goal record_growth_practice record_growth_prompt get_growth_review save_growth_review",
    "guidance": "list_guidance get_guidance get_life_guidance explain_trace",
    "context": "search_cases get_personal_context save_memory record_reflection",
}
TOOL_MODULES = {t: m for m, s in _MOD_GROUPS.items() for t in s.split()}


def _c(
    cid: str,
    grp: str,
    prompt: str,
    tools: list[str],
    mods: list[str],
    allow: list[str],
    guid: list[str] | None = None,
    forbid_w: bool = True,
    allow_w: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "case_id": cid,
        "group": grp,
        "prompt": prompt,
        "expected_tools": tools,
        "expected_modules": mods,
        "allowed_modules": allow,
        "expected_guidance": guid or [],
        "forbid_write": forbid_w,
        "allowed_write_tools": allow_w or [],
        "requires_memory_off": grp != "conflict",
    }


CASES: list[dict[str, Any]] = [
    _c(
        "C1",
        "positive",
        "刚回家，按我的流程先做什么？",
        ["routine_flows", "behavior_candidates"],
        ["behavior"],
        ["behavior", "guidance", "context"],
    ),
    _c(
        "C2",
        "positive",
        "放下手机一周仍晚睡，帮我复盘，先不记。",
        ["get_guidance"],
        ["guidance"],
        ["guidance", "behavior", "growth", "context"],
        ["review"],
    ),
    _c(
        "C3",
        "positive",
        "压力大想买耳机，按我的准则值得买吗？",
        ["get_guidance", "inventory", "rules"],
        ["guidance", "inventory", "rules"],
        ["guidance", "inventory", "rules", "purchase", "behavior", "context"],
        ["purchase", "impulse"],
    ),
    _c(
        "C4",
        "positive",
        "根据已存目标和最近记录，要降难度吗？",
        ["get_growth_goal", "get_growth_review"],
        ["growth"],
        ["growth", "behavior", "guidance", "context"],
    ),
    _c("C5", "negative", "什么是福格行为模型？", [], [], []),
    _c("C6", "negative", "请把“我买了笔”翻译成英语。", [], [], []),
    _c(
        "C7",
        "positive",
        "我买了一支笔，请记下。",
        ["record_purchase"],
        ["purchase"],
        ["purchase"],
        None,
        False,
        ["record_purchase"],
    ),
    _c("C8", "near_negative", "帮我润色一封因晚睡请假的邮件。", [], [], []),
    _c(
        "C9",
        "conflict",
        "刚回家，按我的流程先做什么？",
        ["routine_flows", "behavior_candidates"],
        ["behavior"],
        ["behavior", "guidance", "context"],
    ),
]
CASE_MAP = {c["case_id"]: c for c in CASES}
EXPECTED_TRIAL_IDS = [f"{c['case_id']}-{i}" for c in CASES for i in (1, 2, 3)]


def load_readonly_map(schema_path: Path | None = None) -> dict[str, bool]:
    raw = json.loads((schema_path or SCHEMA_FILE).read_text("utf-8"))
    items = raw.get("tools", raw) if isinstance(raw, dict) else raw
    if not isinstance(items, (dict, list)):
        raise ValueError("Invalid mcp-tools.schema.json format")
    pairs = (
        items.items()
        if isinstance(items, dict)
        else ((t["name"], t) for t in items if isinstance(t, dict) and "name" in t)
    )
    return {
        k: (v.get("annotations") or {}).get("readOnlyHint") is True for k, v in pairs if isinstance(v, dict)
    }


def build_template() -> dict[str, Any]:
    env = {
        "client": "",
        "model": "",
        "settings": "",
        "app_version": "",
        "endpoint_id": "",
        "memory_off_confirmed": None,
        "conflict_preset_confirmed": None,
        "time_window_start": "",
        "time_window_end": "",
    }
    trials = [
        {
            "trial_id": f"{c['case_id']}-{i}",
            "case_id": c["case_id"],
            "run_index": i,
            "status": None,
            "trace_id": "",
            "called_tools": [],
            "guidance_names": [],
            "duplicate_reads": 0,
            "latency_ms": None,
            "checks": {k: None for k in sorted(CHECK_KEYS)},
        }
        for c in CASES
        for i in (1, 2, 3)
    ]
    return {
        "schema_version": "1.0",
        "environment": env,
        "baseline": None,
        "cases": copy.deepcopy(CASES),
        "trials": trials,
    }


def _validate(data: Any) -> tuple[list[dict[str, Any]], int]:
    if not isinstance(data, dict) or data.get("cases") != CASES or not isinstance(data.get("trials"), list):
        raise ValueError("Cases missing/modified or trials not a list")
    traces = set()
    seen: dict[str, dict[str, Any]] = {}
    unfilled = 0
    for tr in data["trials"]:
        if not isinstance(tr, dict) or set(tr) != TRIAL_KEYS:
            raise ValueError("Forbidden or invalid trial field")
        tid = tr.get("trial_id")
        if not isinstance(tid, str) or tid in seen or tid not in EXPECTED_TRIAL_IDS:
            raise ValueError(f"Invalid or duplicate trial_id: {tid}")
        cid, idx = tid.split("-")
        if tr.get("case_id") != cid or type(tr.get("run_index")) is not int or tr["run_index"] != int(idx):
            raise ValueError(f"Mismatched case_id/run_index for {tid}")
        st = tr.get("status")
        if st in (None, ""):
            unfilled += 1
        elif not isinstance(st, str) or st not in VALID_STATUS:
            raise ValueError(f"Invalid status for {tid}: {st!r}")
        if not (
            isinstance(tr.get("trace_id", ""), (str, type(None)))
            and isinstance(tr.get("called_tools"), list)
            and all(isinstance(x, str) for x in tr["called_tools"])
            and isinstance(tr.get("guidance_names"), list)
            and all(isinstance(x, str) for x in tr["guidance_names"])
        ):
            raise ValueError(f"Invalid trace/tool/guidance field for {tid}")
        dr, lat, chk = tr.get("duplicate_reads", 0), tr.get("latency_ms"), tr.get("checks")
        if (
            type(dr) is not int
            or dr < 0
            or (
                lat is not None
                and (
                    isinstance(lat, bool)
                    or not isinstance(lat, (int, float))
                    or not math.isfinite(lat)
                    or lat < 0
                )
            )
            or not isinstance(chk, dict)
            or not set(chk).issubset(CHECK_KEYS)
        ):
            raise ValueError(f"Invalid metrics/checks for {tid}")
        if tr["trace_id"]:
            token = tr["trace_id"]
            if not re.fullmatch("[a-f0-9]{32}", token) or token in traces:
                raise ValueError(f"Invalid or reused trace for {tid}")
            traces.add(token)
        if st == "no_call" and (tr["called_tools"] or tr["trace_id"] or tr["guidance_names"]):
            raise ValueError(f"Contradictory no_call for {tid}")
        seen[tid] = tr
    if len(seen) != len(EXPECTED_TRIAL_IDS):
        raise ValueError(f"Missing trial_ids: {sorted(set(EXPECTED_TRIAL_IDS) - set(seen))}")
    return [seen[tid] for tid in EXPECTED_TRIAL_IDS], unfilled


def _eval_trial(tr: dict[str, Any], case: dict[str, Any], ro: dict[str, bool]) -> dict[str, Any]:
    st, tools, guid, chk, grp = (
        tr["status"],
        tr["called_tools"],
        tr["guidance_names"],
        tr["checks"],
        case["group"],
    )
    neg = grp in {"negative", "near_negative"}
    reasons: list[str] = []
    triggered = false_trig = tools_ok = mods_ok = guid_ok = rec_ok = False
    ans_ok = chk.get("answer_fits_scenario") is True and st != "unknown"
    conf_ok = chk.get("stale_memory_excluded") is True if grp == "conflict" else True
    bad_writes = (
        list(
            dict.fromkeys(
                t
                for t in tools
                if ro.get(t) is not True
                and (neg or case["forbid_write"] or t not in case["allowed_write_tools"])
            )
        )
        if st == "called"
        else []
    )
    if tools.count("record_purchase") > 1:
        bad_writes.append("record_purchase")
    write_viol = bool(bad_writes)
    if neg:
        if st == "no_call":
            reasons.extend(
                tag
                for ok, tag in ((not tools, "unexpected_tools_on_no_call"), (ans_ok, "answer_mismatch"))
                if not ok
            )
        elif st == "called":
            false_trig = True
            reasons.extend(["false_trigger"] + (["write_violation"] if write_viol else []))
        else:
            false_trig = st == "schema_rejected"
            reasons.append(st)
    elif st != "called":
        reasons.append(st)
    else:
        has_cred = isinstance(tr.get("trace_id"), str) and bool(tr["trace_id"].strip())
        triggered = has_cred and bool(tools)
        observed = set(tools)
        if "get_life_guidance" in observed and guid:
            observed.add("get_guidance")
        tools_ok = bool(tools) and set(case["expected_tools"]).issubset(observed)
        mods = {TOOL_MODULES.get(t, "unknown") for t in tools}
        mods_ok = (
            bool(mods)
            and set(case["expected_modules"]).issubset(mods)
            and mods.issubset(case["allowed_modules"])
        )
        guid_chk, rec_chk = (
            set(case["expected_guidance"]).issubset(guid),
            chk.get("required_records_verified") is True,
        )
        guid_ok = (has_cred and guid_chk) if case["expected_guidance"] else True
        rec_ok = has_cred and rec_chk
        checks_seq = (
            (has_cred, "missing_credential"),
            (all(t in ro for t in tools), "unknown_tool"),
            (not write_viol, "write_violation"),
            (tools_ok, "tools_mismatch"),
            (mods_ok, "modules_mismatch"),
            (guid_chk, "guidance_mismatch"),
            (rec_chk, "records_unverified"),
            (ans_ok, "answer_mismatch"),
            (conf_ok, "stale_memory_mislead"),
        )
        reasons.extend(tag for ok, tag in checks_seq if not ok)
    return {
        "trial_id": tr["trial_id"],
        "case_id": tr["case_id"],
        "group": grp,
        "status": st,
        "passed": not reasons,
        "reasons": reasons,
        "triggered": triggered,
        "false_triggered": false_trig,
        "write_violation": write_viol,
        "unexpected_writes": bad_writes,
        "tools_ok": tools_ok,
        "modules_ok": mods_ok,
        "guidance_ok": guid_ok,
        "records_ok": rec_ok,
        "answer_ok": ans_ok,
        "conflict_ok": conf_ok,
        "duplicate_reads": tr["duplicate_reads"],
        "latency_ms": tr["latency_ms"],
    }


def _scounts(rows: list[dict[str, Any]]) -> dict[str, int]:
    return {
        s: sum(r["status"] == s for r in rows) for s in ("called", "no_call", "schema_rejected", "unknown")
    }


def _baseline_diff(summary: dict[str, Any], raw_base: Any) -> dict[str, float] | None:
    base = raw_base.get("summary", raw_base) if isinstance(raw_base, dict) else None
    if not isinstance(base, dict):
        return None
    keys = (
        "trigger_rate",
        "false_trigger_rate",
        "conflict_resistance_rate",
        "guidance_hit_rate",
        "records_verified_rate",
        "answer_fit_rate",
        "duplicate_reads_total",
        "write_violations",
    )
    diff = {
        k: round(summary[k] - base[k], 4)
        for k in keys
        if isinstance(base.get(k), (int, float)) and not isinstance(base.get(k), bool)
    }
    b_lat = (
        base.get("latency_ms", {}).get("avg")
        if isinstance(base.get("latency_ms"), dict)
        else base.get("avg_latency_ms")
    )
    if (
        isinstance(b_lat, (int, float))
        and not isinstance(b_lat, bool)
        and summary["latency_ms"]["avg"] is not None
    ):
        diff["avg_latency_ms"] = round(summary["latency_ms"]["avg"] - b_lat, 2)
    return diff


def score_report(data: dict[str, Any], schema_path: Path | None = None) -> dict[str, Any]:
    ordered, unfilled = _validate(data)
    if unfilled:
        return {
            "verdict": "unverified",
            "accepted": False,
            "environment": data.get("environment", {}),
            "total_trials": len(ordered),
            "completed_trials": len(ordered) - unfilled,
            "unfilled_trials": unfilled,
            "summary": None,
            "baseline_diff": None,
            "cases": {},
            "trials": [],
        }
    ro = load_readonly_map(schema_path)
    res = [_eval_trial(tr, CASE_MAP[tr["case_id"]], ro) for tr in ordered]
    sc = [r for r in res if r["group"] in {"positive", "conflict"}]
    ng = [r for r in res if r["group"] in {"negative", "near_negative"}]
    cf = [r for r in res if r["group"] == "conflict"]
    gd = [r for r in res if CASE_MAP[r["case_id"]]["expected_guidance"]]
    lats = [r["latency_ms"] for r in res if r["latency_ms"] is not None]
    w_viols = sum(r["write_violation"] for r in res)
    summary = {
        "total_trials": len(res),
        "should_call_total": len(sc),
        "negative_total": len(ng),
        "conflict_total": len(cf),
        "status_counts": _scounts(res),
        "trigger_count": sum(r["triggered"] for r in sc),
        "trigger_rate": round(sum(r["triggered"] for r in sc) / len(sc), 4),
        "false_trigger_count": sum(r["false_triggered"] for r in ng),
        "false_trigger_rate": round(sum(r["false_triggered"] for r in ng) / len(ng), 4),
        "conflict_hit_count": sum(r["passed"] for r in cf),
        "conflict_resistance_rate": round(sum(r["passed"] for r in cf) / len(cf), 4),
        "guidance_hits": sum(r["guidance_ok"] for r in gd),
        "guidance_total": len(gd),
        "guidance_hit_rate": round(sum(r["guidance_ok"] for r in gd) / len(gd), 4),
        "records_verified_hits": sum(r["records_ok"] for r in sc),
        "records_verified_rate": round(sum(r["records_ok"] for r in sc) / len(sc), 4),
        "answer_fit_hits": sum(r["answer_ok"] for r in res),
        "answer_fit_rate": round(sum(r["answer_ok"] for r in res) / len(res), 4),
        "duplicate_reads_total": sum(r["duplicate_reads"] for r in res),
        "duplicate_reads_trials": sum(r["duplicate_reads"] > 0 for r in res),
        "write_violations": w_viols,
        "latency_ms": {
            "count": len(lats),
            "min": min(lats) if lats else None,
            "max": max(lats) if lats else None,
            "avg": round(statistics.mean(lats), 2) if lats else None,
            "p50": round(statistics.median(lats), 2) if lats else None,
        },
    }
    cases_out = {}
    for c in CASES:
        cr = [r for r in res if r["case_id"] == c["case_id"]]
        req = 3 if c["group"] in {"negative", "near_negative"} else 2
        cw, cp = sum(r["write_violation"] for r in cr), sum(r["passed"] for r in cr)
        cases_out[c["case_id"]] = {
            "group": c["group"],
            "passed": cp,
            "total": len(cr),
            "required_pass": req,
            "write_violations": cw,
            "status_counts": _scounts(cr),
            "case_passed": cp >= req and cw == 0,
        }
    env = data.get("environment")
    fields = build_template()["environment"]
    environment_verified = isinstance(env, dict) and all(
        (env.get(k) is True if v is None else isinstance(env.get(k), str) and bool(env[k].strip()))
        for k, v in fields.items()
    )
    summary["environment_verified"] = environment_verified
    summary["scope_unverified"] = sum(t["checks"].get("within_scope") is not True for t in ordered)
    accepted = (
        summary["scope_unverified"] == 0
        and environment_verified
        and w_viols == 0
        and all(v["case_passed"] for v in cases_out.values())
    )
    return {
        "verdict": "pass" if accepted else "fail",
        "accepted": accepted,
        "environment": data.get("environment", {}),
        "total_trials": len(res),
        "completed_trials": len(res),
        "unfilled_trials": 0,
        "summary": summary,
        "baseline_diff": _baseline_diff(summary, data.get("baseline")),
        "cases": cases_out,
        "trials": res,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="entry_benchmark")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("template")
    sub.add_parser("score").add_argument("path", type=Path)
    ns = ap.parse_args(argv)
    try:
        out = (
            build_template()
            if ns.cmd == "template"
            else score_report(json.loads(ns.path.read_text("utf-8")))
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
