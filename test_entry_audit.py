"""Stage-1 entry audit tests with real MCP SDK clients and temporary databases only."""

import asyncio
import contextlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import time
import unittest

from mcp import Client

import entry_audit
from mcp_server import create_server

TRACE_RE = re.compile(r"^[0-9a-f]{32}$")
OK_RESULTS = {"ok", "success", "succeeded"}
IDEM_RESULTS = OK_RESULTS | {"replayed", "idempotent"}


class EntryAuditTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "mcp.sqlite3"
        self.audit_path = Path(str(self.db_path) + ".audit.sqlite3")

    async def asyncTearDown(self):
        self.tmp.cleanup()

    def _client(self, db_path=None, *, raise_exceptions=True):
        return Client(create_server(db_path or self.db_path), raise_exceptions=raise_exceptions)

    def _assert_meta(self, result, expected_status="ok"):
        meta = result.meta
        self.assertIsInstance(meta, dict)
        trace_id = meta.get("trace_id")
        self.assertIsInstance(trace_id, str)
        self.assertRegex(trace_id, TRACE_RE)
        self.assertEqual(meta.get("audit_status"), expected_status)
        return trace_id

    def _read_events(self, audit_path=None):
        path = audit_path or self.audit_path
        with contextlib.closing(sqlite3.connect(path)) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute("SELECT * FROM events").fetchall()]

    def _assert_not_in_audit(self, secrets, audit_path=None):
        path = audit_path or self.audit_path
        dumped = json.dumps(self._read_events(path), ensure_ascii=False)
        raw_parts = []
        for candidate in (path, Path(str(path) + "-wal")):
            if candidate.is_file():
                raw_parts.append(candidate.read_bytes().decode("utf-8", errors="ignore"))
        raw_text = " ".join(raw_parts)
        for secret in secrets:
            self.assertNotIn(secret, dumped)
            self.assertNotIn(secret, raw_text)

    async def test_success_audit(self):
        before = time.time() - 2
        async with self._client() as client:
            res = await client.call_tool(
                "record_purchase",
                {
                    "request": {
                        "request_key": "buy-ok",
                        "name": "键盘",
                        "quantity": 1,
                        "total_amount_minor": 19900,
                        "currency": "CNY",
                    }
                },
            )
        after = time.time() + 2

        self.assertFalse(res.is_error)
        self.assertIsNotNone(res.structured_content)
        self.assertTrue(res.structured_content["ok"])
        trace_id = self._assert_meta(res, "ok")
        self.assertTrue(self.audit_path.is_file())

        rec = entry_audit.AuditStore(self.audit_path).lookup(trace_id)
        self.assertIsInstance(rec, dict)
        self.assertEqual(rec["trace_id"], trace_id)
        self.assertEqual(rec["tool"], "record_purchase")
        self.assertIn(rec["result"], OK_RESULTS)

        rows = [row for row in self._read_events() if row["trace_id"] == trace_id]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tool"], "record_purchase")
        self.assertIsInstance(rows[0]["created_at"], (int, float))
        self.assertGreaterEqual(rows[0]["created_at"], before)
        self.assertLessEqual(rows[0]["created_at"], after)

    async def test_business_rejection_audit(self):
        async with self._client() as client:
            res = await client.call_tool(
                "save_memory",
                {
                    "request": {
                        "request_key": "mem-denied",
                        "authorized": False,
                        "kind": "hypothesis",
                        "content": "未授权不应写入",
                        "source": "inference",
                        "scope": "练习",
                    }
                },
            )
        self.assertFalse(res.is_error)
        self.assertIsNotNone(res.structured_content)
        self.assertFalse(res.structured_content["ok"])
        trace_id = self._assert_meta(res, "ok")

        rec = entry_audit.AuditStore(self.audit_path).lookup(trace_id)
        self.assertIsInstance(rec, dict)
        self.assertEqual(rec["tool"], "save_memory")
        self.assertIsInstance(rec["result"], str)
        self.assertTrue(rec["result"])
        self.assertNotIn(rec["result"], OK_RESULTS | {"schema_rejected"})

    async def test_schema_rejected_audit(self):
        res = None
        rejected = False
        async with self._client(raise_exceptions=False) as client:
            try:
                res = await client.call_tool(
                    "record_purchase",
                    {"request": {"request_key": "bad-schema", "quantity": "not-an-int"}},
                )
            except Exception:
                rejected = True
            else:
                rejected = bool(res.is_error) or (
                    isinstance(res.structured_content, dict) and res.structured_content.get("ok") is False
                )
        self.assertTrue(rejected, "Expected invalid parameters to be rejected")

        store = entry_audit.AuditStore(self.audit_path)
        meta = getattr(res, "meta", None) if res is not None else None
        if isinstance(meta, dict) and "trace_id" in meta:
            trace_id = self._assert_meta(res, "ok")
            rec = store.lookup(trace_id)
            self.assertIsInstance(rec, dict)
            self.assertEqual(rec["tool"], "record_purchase")
            self.assertEqual(rec["result"], "schema_rejected")
        else:
            self.assertTrue(self.audit_path.is_file())
            matches = [
                row
                for row in self._read_events()
                if row.get("tool") == "record_purchase" and row.get("result") == "schema_rejected"
            ]
            self.assertTrue(matches, "Expected schema_rejected row in events table")
            trace_id = matches[-1]["trace_id"]
            self.assertRegex(trace_id, TRACE_RE)
            rec = store.lookup(trace_id)
            self.assertIsInstance(rec, dict)
            self.assertEqual(rec["result"], "schema_rejected")

    async def test_sensitive_content_excluded(self):
        mem_secret = "SENSITIVE_MEMORY_BODY_918273"
        exp_secret = "SENSITIVE_EXPECTED_BODY_645312"
        obs_secret = "SENSITIVE_OBSERVED_BODY_774411"

        async with self._client() as client:
            r_mem = await client.call_tool(
                "save_memory",
                {
                    "request": {
                        "request_key": "mem-secret",
                        "authorized": True,
                        "kind": "hypothesis",
                        "content": mem_secret,
                        "source": "inference",
                        "scope": "练习",
                    }
                },
            )
            r_ref = await client.call_tool(
                "record_reflection",
                {
                    "request": {
                        "request_key": "ref-secret",
                        "authorized": True,
                        "topic": "练习",
                        "signal": "low_effect",
                        "expected": exp_secret,
                        "observed": obs_secret,
                    }
                },
            )
            r_ctx = await client.call_tool(
                "get_personal_context",
                {
                    "request": {
                        "purpose": "测试",
                        "domains": ["memory"],
                        "authorized_domains": ["memory"],
                    }
                },
            )

        tids = []
        for res in (r_mem, r_ref, r_ctx):
            self.assertFalse(res.is_error)
            self.assertTrue(res.structured_content["ok"])
            tids.append(self._assert_meta(res, "ok"))

        store = entry_audit.AuditStore(self.audit_path)
        secrets = (mem_secret, exp_secret, obs_secret)
        for tid in tids:
            rec = store.lookup(tid)
            self.assertIsInstance(rec, dict)
            dumped = json.dumps(rec, ensure_ascii=False)
            for secret in secrets:
                self.assertNotIn(secret, dumped)
        self._assert_not_in_audit(secrets)

    async def test_expired_event_excluded(self):
        async with self._client() as client:
            first = await client.call_tool("list_guidance", {"request": {"domain": "growth"}})
            self.assertFalse(first.is_error)
            old_tid = self._assert_meta(first, "ok")

            store = entry_audit.AuditStore(self.audit_path)
            self.assertIsInstance(store.lookup(old_tid), dict)

            with contextlib.closing(sqlite3.connect(self.audit_path)) as conn:
                conn.execute("UPDATE events SET created_at = ? WHERE trace_id = ?", (1, old_tid))
                conn.commit()

            second = await client.call_tool("list_guidance", {"request": {"domain": "growth"}})
            self.assertFalse(second.is_error)
            fresh_tid = self._assert_meta(second, "ok")

        self.assertIsNone(store.lookup(old_tid))
        fresh_rec = store.lookup(fresh_tid)
        self.assertIsInstance(fresh_rec, dict)
        self.assertEqual(fresh_rec["trace_id"], fresh_tid)

    async def test_missing_trace_id_returns_none(self):
        async with self._client() as client:
            res = await client.call_tool("list_guidance", {"request": {"domain": "growth"}})
            self.assertFalse(res.is_error)
            self._assert_meta(res, "ok")

        store = entry_audit.AuditStore(self.audit_path)
        self.assertIsNone(store.lookup(""))
        self.assertIsNone(store.lookup("not-a-valid-trace-id"))
        self.assertIsNone(store.lookup("0" * 32))

    async def test_unwritable_audit_path_degrades_gracefully(self):
        bad_db = Path(self.tmp.name) / "degraded.sqlite3"
        blocked_audit = Path(str(bad_db) + ".audit.sqlite3")
        blocked_audit.mkdir()

        async with self._client(bad_db) as client:
            res = await client.call_tool(
                "record_purchase",
                {
                    "request": {
                        "request_key": "buy-degraded",
                        "name": "鼠标垫",
                        "quantity": 1,
                        "total_amount_minor": 3900,
                        "currency": "CNY",
                    }
                },
            )
        self.assertFalse(res.is_error)
        self.assertIsNotNone(res.structured_content)
        self.assertTrue(res.structured_content["ok"])
        self._assert_meta(res, "unavailable")
        self.assertTrue(blocked_audit.is_dir())

    async def test_idempotent_calls_audited(self):
        req = {
            "request_key": "idem-buy-1",
            "name": "鼠标",
            "quantity": 2,
            "total_amount_minor": 40000,
            "currency": "CNY",
        }
        async with self._client() as client:
            r1 = await client.call_tool("record_purchase", {"request": req})
            r2 = await client.call_tool("record_purchase", {"request": req})

        self.assertFalse(r1.is_error)
        self.assertFalse(r2.is_error)
        self.assertTrue(r1.structured_content["ok"])
        self.assertTrue(r2.structured_content["ok"])
        self.assertEqual(r1.structured_content, r2.structured_content)

        tid1 = self._assert_meta(r1, "ok")
        tid2 = self._assert_meta(r2, "ok")
        self.assertNotEqual(tid1, tid2)

        store = entry_audit.AuditStore(self.audit_path)
        rec1 = store.lookup(tid1)
        rec2 = store.lookup(tid2)
        self.assertIsInstance(rec1, dict)
        self.assertIsInstance(rec2, dict)
        self.assertEqual(rec1["tool"], "record_purchase")
        self.assertEqual(rec2["tool"], "record_purchase")
        self.assertIn(rec1["result"], OK_RESULTS)
        self.assertIn(rec2["result"], IDEM_RESULTS)

    async def test_get_guidance_body_and_reuse(self):
        async with self._client() as client:
            r1 = await client.call_tool(
                "get_guidance",
                {"request": {"names": ["growth", "review"]}},
            )
            self.assertFalse(r1.is_error)
            self.assertTrue(r1.structured_content["ok"])
            tid1 = self._assert_meta(r1, "ok")
            mods1 = r1.structured_content["data"]["modules"]
            self.assertEqual(len(mods1), 5)
            self.assertTrue(all(isinstance(m.get("body"), str) and m["body"].strip() for m in mods1))

            known = {m["name"]: m["revision"] for m in mods1}
            r2 = await client.call_tool(
                "get_guidance",
                {"request": {"names": ["growth", "review"], "detail": "full", "known": known}},
            )
            self.assertFalse(r2.is_error)
            self.assertTrue(r2.structured_content["ok"])
            tid2 = self._assert_meta(r2, "ok")
            self.assertNotEqual(tid1, tid2)
            mods2 = r2.structured_content["data"]["modules"]
            self.assertEqual(len(mods2), len(mods1))
            for mod in mods2:
                self.assertTrue(mod.get("reuse_full"))
                self.assertNotIn("body", mod)

        store = entry_audit.AuditStore(self.audit_path)
        rec1 = store.lookup(tid1)
        rec2 = store.lookup(tid2)
        self.assertIsInstance(rec1, dict)
        self.assertIsInstance(rec2, dict)
        self.assertEqual(rec1["tool"], "get_guidance")
        self.assertEqual(rec2["tool"], "get_guidance")
        self.assertIn(rec1["result"], OK_RESULTS)
        self.assertIn(rec2["result"], OK_RESULTS)

        self.assertEqual({m["form"] for m in rec1["guidance_modules"]}, {"full"})
        self.assertEqual({m["form"] for m in rec2["guidance_modules"]}, {"reuse"})
        self.assertEqual(rec1["expand_reason"], "dependency")
        self.assertEqual(self.audit_path.stat().st_mode & 0o777, 0o600)
        snippets = []
        for mod in mods1:
            body = mod["body"].strip()
            snippets.append(body)
            meta_text = " ".join(str(mod.get(k, "")) for k in ("name", "description", "summary"))
            for line in body.splitlines():
                line = line.strip()
                if len(line) >= 16 and line not in meta_text:
                    snippets.append(line)
                    break
        for rec in (rec1, rec2):
            dumped = json.dumps(rec, ensure_ascii=False)
            for snippet in snippets:
                self.assertNotIn(snippet, dumped)
        self._assert_not_in_audit(snippets)


if __name__ == "__main__":
    unittest.main()
