import asyncio
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mcp import Client
from life_entry import Entry, Grant, Request, ALL, effective
from mcp_server import create_server
from service import Assistant

HOST = Grant("test-user", "session", ALL, explain=True)


class EntryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "entry.sqlite3"
        self.api = Assistant(self.path)
        self.entry = Entry(self.path)

    def ask(self, grant=HOST, **kwargs):
        return self.entry.query(Request(**dict({"intent": "analyze_personal_problem"}, **kwargs)), grant)

    def test_four_turns(self):
        for i, fact in enumerate(["晚到", "晚睡", "已经放下手机", "不确定是否焦虑"]):
            out = self.ask(user_facts=[fact], hypotheses=["可能焦虑"] if i == 3 else [], domains=["growth"])
            self.assertEqual(out["reported_facts"], [fact])
            self.assertTrue(all("body" in m for m in out["modules"]))
        self.assertIn("可能焦虑", out["hypotheses"])
        self.assertFalse(out["verified_facts"])
        self.assertNotIn("context_id", out)
        with self.assertRaises(ValueError):
            self.ask(context_id="other_chat")

    def test_refresh(self):
        args = dict(intent="purchase", domains=["rules"])
        out = self.ask(**args)
        self.assertEqual(out["domain_status"]["rules"], "empty")
        created = self.api.create_rule("create", content="等待72小时")
        out = self.ask(**args)
        self.assertIn("72", str(out["verified_facts"]))
        self.assertIn("body", out["modules"][0])
        self.assertEqual(self.ask(**args)["domain_status"]["rules"], "available")
        changed = self.api.update_rule(
            "pause", rule_id=created["rule_id"], expected_version=1, is_active=False
        )
        self.assertEqual(self.ask(**args)["domain_status"]["rules"], "empty")
        self.api.undo("undo", changed["operation_id"])
        self.assertIn("72", str(self.ask(**args)["verified_facts"]))
        args["authorized_domains"] = []
        self.assertEqual(self.ask(**args)["domain_status"]["rules"], "not_authorized")

    def test_denied(self):
        self.api.record_owned("own", name="synthetic")
        request = dict(intent="purchase", domains=["inventory"], authorized_domains=["inventory"])
        with patch.dict(os.environ, ASSISTANT_CONTEXT_DOMAINS="memory"):
            for grant in (None, effective(HOST), replace(HOST, purposes=frozenset({"growth"}))):
                self.assertNotIn("synthetic", str(self.ask(grant, **request)))
        self.assertEqual(self.ask(intent="general", domains=["inventory"])["modules"], [])
        self.assertFalse(self.ask(intent="review", domains=["inventory"])["verified_facts"])
        self.assertTrue(self.ask(requested_guidance=["unknown"])["partial"])

    def test_timeout_and_page(self):
        for n in range(2):
            self.api.record_owned("own" + str(n), name="item" + str(n))
        args = dict(intent="purchase", domains=["inventory"], limit=1)
        out = self.ask(**args)
        self.assertTrue(out["has_more"])
        self.assertFalse(self.ask(**args, offset=1)["has_more"])
        ref = out["verified_facts"][0]["ref"]
        self.assertEqual(self.ask(**args, layer=3, refs=[ref])["verified_facts"][0]["ref"], ref)
        with patch("life_entry.read_domain", side_effect=TimeoutError) as mock:
            self.assertEqual(self.ask(**args)["domain_status"]["inventory"], "unavailable")
            self.assertEqual(mock.call_count, 2)

    def test_protocol(self):
        async def run():
            grants = [HOST]
            server = create_server(self.path, grant_provider=lambda _: grants[0])
            async with Client(server) as client:

                async def call(name="get_life_guidance", **kwargs):
                    return await client.call_tool(name, {"request": kwargs})

                r = await call(intent="review", domains=["growth"], user_facts=["private fact"])
                self.assertEqual(r.structured_content["data"]["domain_status"]["growth"], "empty")
                tid = r.meta["trace_id"]
                ex = (await call("explain_trace", trace_id=tid)).structured_content
                self.assertTrue(ex["ok"], ex)
                self.assertNotIn("private fact", str(ex))
                self.assertEqual(ex["data"]["guidance_records"][0]["delivery_mode"], "body_returned")
                for grants[0] in [None, replace(HOST, session="other"), replace(HOST, domains=frozenset())]:
                    self.assertFalse((await call("explain_trace", trace_id=tid)).structured_content["ok"])
                for invalid in [
                    dict(path="/tmp"),
                    dict(action="update"),
                    dict(constraints={"read_only": False}),
                ]:
                    self.assertTrue((await call(intent="review", **invalid)).is_error)
                self.assertTrue((await call("explain_trace", trace_id=tid, all=True)).is_error)
            with patch.dict(os.environ, LIFE_ENTRY="0"):
                async with Client(create_server(self.path)) as client:
                    self.assertEqual(len((await client.list_tools()).tools), 47)

        asyncio.run(run())
