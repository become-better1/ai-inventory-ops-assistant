"""Deterministic contract checks only. Never score these as model decisions."""

import asyncio
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mcp import Client
from database import connect
from entry_benchmark import build_template
from life_entry import Grant, ALL
from mcp_server import create_server
from service import Assistant
from test_growth import PLAN, D


class ContractReplay(unittest.TestCase):
    def test_matrix(self):
        async def run():
            trials = build_template()["trials"]
            self.assertEqual(len(trials), 27)
            for row in trials:
                with self.subTest(case=row["trial_id"]), TemporaryDirectory() as folder:
                    await self.run_case(Path(folder) / "sample.db", row["case_id"])

        asyncio.run(run())

    async def run_case(self, path, case):
        api = Assistant(path)

        def count():
            with closing(connect(path)) as c:
                return c.execute("SELECT count(*) FROM operations").fetchone()[0]

        server = create_server(path, grant_provider=lambda _: Grant("fixture", "trial", ALL))
        async with Client(server) as client:

            async def call(tool, **request):
                result = await client.call_tool(tool, {"request": request})
                self.assertFalse(result.is_error)
                self.assertTrue(result.structured_content["ok"], result)
                return result.structured_content["data"]

            async def entry(**kw):
                return await call("get_life_guidance", **kw)

            if case in ("C1", "C9"):
                flow = api.create_routine_flow(
                    "flow",
                    flow=dict(name="晚间", content="回家"),
                    stages=[dict(name="回家", content="收拾")],
                )
                scope = dict(flow_id=flow["flow_id"], stage_id=flow["stage_ids"][0])
                for text in ("旧安排", "挂钥匙"):
                    api.create_behavior_rule(
                        text,
                        rule=dict(
                            scope, kind="action", content=text, behavior=text, is_active=text != "旧安排"
                        ),
                    )
                start = count()
                data = await entry(
                    intent="behavior", domains=["behavior"], user_facts=["旧安排"] if case == "C9" else []
                )
                self.assertNotIn("旧安排", str(data["verified_facts"]))
                self.assertTrue((await call("routine_flows", active_only=True))["items"])
                choices = await call("behavior_candidates", context=scope)
                self.assertEqual([v["behavior"] for v in choices["matched"]], ["挂钥匙"])
            elif case in ("C2", "C4"):
                api.change_growth_goal(
                    request_key="g",
                    action="start",
                    today=D,
                    authorized=True,
                    confirmed=True,
                    reason="练习",
                    direction="表达",
                    plan=PLAN,
                )
                g = api.get_growth_goal(today=D)["goal"]
                api.record_growth_practice(
                    request_key="p",
                    goal_id=g["id"],
                    expected_version=g["version"],
                    today=D,
                    day=D,
                    authorized=True,
                    source="user",
                    summary="完成",
                    observed_at=D,
                    level="minimum_met",
                )
                start = count()
                data = await entry(intent="review", domains=["growth", "practice"], layer=2)
                self.assertIn("review", [m["name"] for m in data["modules"]])
                self.assertEqual(data["current_goal"], "growth:" + g["id"])
                review = await call("get_growth_review", goal_id=g["id"], today=D, start=D, end=D)
                self.assertEqual(review["minimum"], 1)
            elif case == "C3":
                api.record_owned("own", name="耳机")
                api.create_rule("cool", content="冷静72小时")
                start = count()
                data = await entry(intent="impulse", domains=["inventory", "rules"])
                self.assertTrue({"purchase", "impulse"} <= {m["name"] for m in data["modules"]})
                self.assertEqual({r["domain"] for r in data["verified_facts"]}, {"inventory", "rules"})
            elif case == "C7":
                start = count()
                for _ in range(2):
                    await call("record_purchase", request_key="pen", name="笔", quantity=1)
                self.assertEqual(count(), start + 1)
                self.assertEqual(api.inventory()[0]["quantity"], 1)
                return
            else:
                # Negative cases exercise the fallback if the client routed incorrectly.
                api.record_owned("secret", name="不应读取")
                start = count()
                data = await entry(intent="general", domains=["inventory"], requested_guidance=["growth"])
                self.assertFalse(data["verified_facts"] or data["modules"])
            self.assertEqual(count(), start)
