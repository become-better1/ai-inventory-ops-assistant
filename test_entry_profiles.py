import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mcp.server
from mcp import Client

from mcp_server import create_server


class TestEntryProfiles(unittest.IsolatedAsyncioTestCase):
    async def _list_tools(self, db_path: Path, profile: str) -> list[dict]:
        with patch.dict(os.environ, {"ASSISTANT_ENTRY_PROFILE": profile}):
            async with Client(create_server(db_path), raise_exceptions=True) as client:
                tools = (await client.list_tools()).tools
        return [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools]

    async def test_entry_profile_switch_and_baseline_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            default_tools = await self._list_tools(root / "default.sqlite3", "")
            baseline_tools = await self._list_tools(root / "baseline.sqlite3", "baseline")

        self.assertEqual(len(default_tools), 49)
        self.assertEqual(len(baseline_tools), 49)
        self.assertEqual([t["name"] for t in default_tools], [t["name"] for t in baseline_tools])

        for default_tool, baseline_tool in zip(default_tools, baseline_tools):
            d_other = {k: v for k, v in default_tool.items() if k != "description"}
            b_other = {k: v for k, v in baseline_tool.items() if k != "description"}
            self.assertEqual(d_other, b_other, msg=default_tool["name"])
            self.assertNotEqual(
                default_tool.get("description"), baseline_tool.get("description"), msg=default_tool["name"]
            )

        default_desc = {t["name"]: t["description"] for t in default_tools}
        baseline_desc = {t["name"]: t["description"] for t in baseline_tools}

        rp_default, rp_base = default_desc["record_purchase"], baseline_desc["record_purchase"]
        self.assertIn("简单操作", rp_default)
        self.assertIn("已购", rp_default)
        self.assertIn("已经下单付完款了", rp_default)
        if "想买" in rp_base:
            self.assertIn("想买", rp_default)
        self.assertNotIn("简单操作", rp_base)
        self.assertNotIn("已经下单付完款了", rp_base)

        ubr_default, ubr_base = default_desc["update_behavior_rule"], baseline_desc["update_behavior_rule"]
        self.assertIn("重要修改", ubr_default)
        self.assertIn("跳过", ubr_default)
        self.assertIn("今天跳过不改长期准则", ubr_default)
        self.assertNotIn("重要修改", ubr_base)
        self.assertNotIn("今天跳过不改长期准则", ubr_base)

        categories = {desc.split("]", 1)[0] for desc in default_desc.values()}
        self.assertEqual(categories, {"[入口", "[专业查询", "[简单操作", "[重要修改"})

    async def test_call_tool_timeout_logged_to_audit_db(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / "timeout.sqlite3"
            audit_path = Path(str(db_path) + ".audit.sqlite3")
            with patch.object(mcp.server.MCPServer, "call_tool", side_effect=TimeoutError):
                with self.assertRaises(TimeoutError):
                    await create_server(db_path).call_tool("inventory", {"request": {}})

            self.assertTrue(audit_path.exists())
            conn = sqlite3.connect(audit_path)
            try:
                conn.row_factory = sqlite3.Row
                rows = conn.execute("SELECT * FROM events").fetchall()
            finally:
                conn.close()

            timeout_rows = [dict(row) for row in rows if row["result"] == "timeout"]
            self.assertEqual(len(timeout_rows), 1)
            self.assertIn("inventory", timeout_rows[0].values())


if __name__ == "__main__":
    unittest.main()
