"""End-to-end decisions use fresh, synthetic SQLite data only."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mcp import Client
from life_entry import Entry, Request, Grant, ALL, effective
from mcp_server import create_server
from service import Assistant

HOST = Grant("fixture", "test-session", ALL, sensitive=True, explain=True)


class LifeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.api = Assistant(Path(tmp.name) / "fixture.db")
        self.entry = Entry(self.api.path)

    def ask(self, **changes):
        args = dict(intent="growth", domains=["growth", "memory"], layer=3)
        return self.entry.query(Request(**{**args, **changes}), effective(HOST))

    def test_association_lifecycle(self):
        args = dict(
            kind="hypothesis",
            content="手机影响睡眠",
            source="inference",
            scope="growth",
            authorized=True,
            association=dict(left="手机", right="晚睡", situation="睡前", supports=["a", "a"]),
        )
        saved = self.api.save_memory(request_key="one", **args)
        self.assertEqual(self.ask()["verified_facts"][0]["details"]["evidence_state"], "unverified")
        update = dict(args, memory_id=saved["memory_id"], confirmed=True, version=1)
        update["association"] = dict(args["association"], counterexamples=["b"])
        revised = self.api.save_memory(request_key="two", **update)
        data = self.ask()
        self.assertTrue(data["conflicts"])
        self.assertEqual(data["verified_facts"][0]["details"]["status"], "pending")
        with self.assertRaises(ValueError):
            self.api.save_memory(request_key="stale", **update)
        with patch("guidance.audit", side_effect=ValueError), self.assertRaises(ValueError):
            self.api.save_memory(request_key="rollback", **dict(update, version=2))
        update["association"]["attitude"] = "denied"
        denied = self.api.save_memory(request_key="three", **dict(update, version=2))
        self.assertEqual(self.ask()["verified_facts"], [])
        with self.assertRaises(ValueError):
            self.api.undo("bad", revised["operation_id"])
        self.api.undo("restore", denied["operation_id"])
        self.assertTrue(self.ask()["conflicts"])
        with patch.dict(os.environ, LIFE_ASSOCIATIONS="0"):
            self.assertEqual(self.ask()["verified_facts"], [])
            self.assertEqual(self.api.inventory(), [])

    def test_preference_and_sensitive(self):
        for scope in ("growth", "global"):
            self.api.save_memory(
                request_key=scope,
                kind="preference",
                source="user",
                status="confirmed",
                scope=scope,
                authorized=True,
                confirmed=True,
                content=scope,
                sensitive=scope == "growth",
            )
        args = dict(constraints={"sensitive_confirmed": True})
        with patch.dict(os.environ, LIFE_SENSITIVE="0"):
            self.assertEqual(self.ask(**args)["preference"]["source"], "global")
        with patch.dict(os.environ, LIFE_SENSITIVE="1"):
            self.assertEqual(self.ask(**args)["preference"]["source"], "domain")
            self.assertEqual(self.ask()["preference"]["source"], "global")
            listen = self.ask(current_preference="listen")
            self.assertEqual(listen["intervention_level"], "P0")
            self.assertFalse(listen["verified_facts"])
            self.assertEqual(self.ask(**args)["preference"]["source"], "domain")

    def test_expansion(self):
        args = dict(intent="growth", domains=["growth"], related_domains=["behavior"])
        self.assertNotIn("behavior", self.ask(**args)["domain_status"])
        args["constraints"] = {"allow_cross_domain": True}
        self.assertEqual(self.ask(**args)["domain_status"]["behavior"], "empty")
        self.assertEqual(
            self.ask(**args, authorized_domains=["growth"])["domain_status"]["behavior"], "not_authorized"
        )

    def note(self, key, signal, **extra):
        return self.api.record_reflection(
            request_key=key,
            topic="晚到",
            signal=signal,
            observed="没有数据",
            expected="可核实",
            authorized=True,
            **extra,
        )

    def test_dedup(self):
        item = dict(mode="proactive", topic="晚到", kind="nudge", stage_confirmed=True, event_key="today")

        def ask(**changes):
            return self.ask(domains=["reflection"], intervention={**item, **changes})["intervention_level"]

        self.assertEqual(ask(), "P2")
        self.assertEqual(ask(stage_confirmed=False), "P0")
        self.assertEqual(ask(kind="review"), "P0")
        self.note("no", "decline", confirmed=True)
        self.assertEqual(ask(), "P0")
        self.assertEqual(ask(mode="explicit"), "P1")
        self.assertEqual(ask(), "P0")
        self.note("yes", "resume", confirmed=True)
        with patch.dict(os.environ, LIFE_PROACTIVE="0"):
            self.assertEqual(ask(), "P0")
            self.assertEqual(ask(mode="explicit"), "P1")

        def reserve(key):
            try:
                return self.note(key, "periodic", intervention=item)["intervention_level"]
            except ValueError:
                return "blocked"

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(reserve, ("review", "event")), ["P2", "blocked"])
        self.assertEqual(ask(), "P0")
        self.assertEqual(ask(mode="explicit"), "P1")

    def test_gap(self):
        gap = dict(
            topic="晚到",
            missing_data="睡眠时长",
            blocks_judgment=True,
            relevant_sources=["watch", "growth"],
            proposal_authorized=True,
        )
        plan = self.ask(layer=4, gap=gap)["gap_action"]
        self.assertEqual(plan["use_sources"], ["growth"])
        self.assertFalse(plan["connect_device"])

        def record(key, ref):
            return self.note(key, "missing_data", evidence=[ref], gap=gap, confirmed=True)

        first = record("one", "ref1")
        self.assertIsNone(record("repeat", "ref1")["draft"])
        last = record("two", "ref2")
        self.assertEqual(first["reflection_id"], last["reflection_id"])
        self.assertEqual(last["draft"]["status"], "pending_review")
        self.assertEqual(last["draft"]["evidence"], ["ref1", "ref2"])
        self.api.undo("reverse", last["operation_id"])
        self.assertNotIn("draft", self.ask(domains=["reflection"])["verified_facts"][0]["details"])

    def test_mcp_boundaries(self):
        async def run():
            async with Client(create_server(self.api.path)) as client:

                async def call(name, **kwargs):
                    r = await client.call_tool(name, {"request": kwargs})
                    self.assertTrue(r.structured_content["ok"], r)
                    return r.structured_content["data"]

                await call(
                    "save_memory",
                    kind="experience",
                    authorized=True,
                    content="测试",
                    source="user",
                    scope="growth",
                    request_key="save",
                    association=dict(left="晚到", right="晚睡", supports=["1", "2"]),
                )
                data = await call("get_life_guidance", intent="review", domains=["memory"], layer=3)
                self.assertFalse(data["verified_facts"])
                self.assertTrue(data["modules"])
                old = await call(
                    "get_personal_context",
                    purpose="复盘",
                    domains=["memory"],
                    authorized_domains=["memory"],
                )
                self.assertEqual(old["items"][0]["details"]["evidence_state"], "supported")

        asyncio.run(run())

    def test_gap_replay_and_grant(self):
        gap = dict(topic="晚到", missing_data="sleep", blocks_judgment=True, proposal_authorized=True)
        with self.assertRaises(ValueError):
            self.note("deny", "missing_data", gap=gap, evidence=["a"])
        for i in range(34):
            self.note("r" + str(i), "missing_data", confirmed=True, gap=gap, evidence=[str(i)])
        result = self.note(
            "again", "missing_data", gap=dict(gap, proposal_authorized=False), evidence=["0"]
        )
        self.assertIsNone(result["draft"])
        record = self.ask(domains=["reflection"])["verified_facts"][0]["details"]
        self.assertEqual(record["occurrences"], 34)
        self.assertEqual(len(record["draft"]["evidence"]), 34)

    def test_host_failure_does_not_grant_legacy_context(self):
        async def run():
            async with Client(create_server(self.api.path, grant_provider=lambda _: None)) as client:
                query = dict(purpose="review", domains=["memory"], authorized_domains=["memory"])
                result = await client.call_tool("get_personal_context", {"request": query})
                self.assertFalse(result.structured_content["ok"])
                result = await client.call_tool("get_life_guidance", {"request": {"intent": "growth"}})
                self.assertEqual(result.structured_content["data"]["modules"][0]["detail"], "method")

        asyncio.run(run())

    def test_refusal_survives_toggle_and_manual_review(self):
        self.note("decline", "decline", confirmed=True)
        item = dict(mode="proactive", topic="晚到", kind="nudge", stage_confirmed=True, event_key="today")
        for enabled in ("0", "1"):
            with patch.dict(os.environ, LIFE_PROACTIVE=enabled):
                self.assertEqual(
                    self.ask(domains=["reflection"], intervention=item)["intervention_level"], "P0"
                )
                self.assertIn("review", [m["name"] for m in self.ask(intent="review")["modules"]])
                with self.assertRaises(ValueError):
                    self.note("check" + enabled, "periodic", intervention=item)

    def test_skip_and_expansion_cycle(self):
        self.api.create_behavior_rule(
            "active", rule=dict(kind="action", behavior="整理", content="整理房间")
        )
        args = dict(intent="behavior", domains=["behavior"], related_domains=["growth", "behavior"])
        s = self.ask(**args, constraints=dict(allow_cross_domain=True, skip_today=True))
        self.assertEqual(s["domain_status"], dict(growth="empty", behavior="skipped"))
        self.assertFalse(s["verified_facts"])
        self.assertEqual(len(self.ask(**args)["verified_facts"]), 1)
        with self.assertRaises(ValueError):
            self.ask(related_domains=["unknown"])

    def test_no_claim_without_eligibility(self):
        item = dict(mode="proactive", topic="晚到", kind="review", stage_confirmed=True, event_key="today")
        with self.assertRaises(ValueError):
            self.note("empty", "periodic", intervention=item, today="2026-12-29")
        from test_growth import PLAN, D

        self.api.change_growth_goal(
            request_key="goal",
            action="start",
            today=D,
            authorized=True,
            confirmed=True,
            reason="练习",
            direction="表达",
            plan=PLAN,
        )
        with self.assertRaises(ValueError):
            self.note("early", "periodic", intervention=item, today=D)
        self.assertEqual(
            self.note("due", "periodic", intervention=item, today="2026-01-08")["intervention_level"], "P2"
        )
