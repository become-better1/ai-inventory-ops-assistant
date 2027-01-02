"""Read-only personal guidance. A trusted host supplies the grant out of band."""

from collections import OrderedDict
from contextlib import closing
from contextvars import ContextVar
from dataclasses import dataclass
import json
import os
import sqlite3
from threading import RLock
import time
from typing import Annotated, Literal, get_args

from pydantic import Field
import adaptive
import guidance
from life_associations import preference
from life_intervention import Intervention, Gap, check_prompt, gap_action
from database import connect
from growth_protocol import Strict, Day

Short = Annotated[str, Field(min_length=1, max_length=360, pattern=r"\S")]
Name = Annotated[str, Field(pattern=r"^[a-z][a-z_-]{0,47}$")]
ALL = frozenset(get_args(adaptive.Domain))
BINDING = ContextVar("life_host_grant", default=None)


@dataclass(frozen=True)
class Grant:
    subject: str
    session: str
    domains: frozenset[str]
    sensitive: bool = False
    explain: bool = False
    purposes: frozenset[str] | None = None


def effective(grant):
    if not grant or not grant.subject.strip() or not grant.session.strip():
        return None
    ceiling = os.getenv("ASSISTANT_CONTEXT_DOMAINS")
    domains = ALL if ceiling is None else frozenset(s.strip() for s in ceiling.split(","))
    return Grant(
        grant.subject,
        grant.session,
        domains & grant.domains & ALL,
        grant.sensitive and os.getenv("LIFE_SENSITIVE") == "1",
        grant.explain and os.getenv("LIFE_EXPLAIN", "1") == "1",
        grant.purposes,
    )


class Constraints(Strict):
    read_only: Literal[True] = True
    allow_cross_domain: bool = False
    sensitive_confirmed: bool = False
    skip_today: bool = False


class Request(Strict):
    intent: Literal[
        "analyze_personal_problem",
        "review",
        "purchase",
        "impulse",
        "behavior",
        "growth",
        "listen",
        "general",
    ]
    domains: list[adaptive.Domain] = Field(default_factory=list, max_length=9)
    authorized_domains: list[adaptive.Domain] | None = Field(default=None, max_length=9)
    related_domains: list[adaptive.Domain] = Field(default_factory=list, max_length=9)
    complexity: Literal["low", "medium", "high"] = "medium"
    intervention: Intervention | None = None
    gap: Gap | None = None
    requested_guidance: list[Name] = Field(default_factory=list, max_length=10)
    user_facts: list[Short] = Field(default_factory=list, max_length=8)
    user_needs: list[Short] = Field(default_factory=list, max_length=5)
    hypotheses: list[Short] = Field(default_factory=list, max_length=5)
    summary: Short | None = None
    constraints: Constraints = Field(default_factory=Constraints)
    layer: int = Field(default=1, ge=1, le=4)
    refs: list[Short] = Field(default_factory=list, max_length=12)
    limit: int = Field(default=5, ge=1, le=12)
    offset: int = Field(default=0, ge=0, le=1000000)
    query: Short | None = None
    topic: Short | None = None
    today: Day | None = None
    current_preference: Literal["brief", "detailed", "listen"] | None = None


class Explain(Strict):
    trace_id: str = Field(pattern=r"^[0-9a-f]{32}$")


MODELS = {"get_life_guidance": Request, "explain_trace": Explain}
DESCRIPTIONS = {
    "get_life_guidance": (
        "复杂个人问题、消费判断和复盘先按意图读取指导与获准事实。未核实需用已授权专业查询补充。只读，不用于普通问答或简单记账。",
        True,
    ),
    "explain_trace": ("用户询问依据时按本次会话的 trace_id 核实最小调用凭据，不提供正文。", True),
}
ROUTES = {
    "review": (["review"], {"growth", "practice", "review", "memory", "reflection"}),
    "purchase": (["purchase"], {"inventory", "rules", "purchases", "memory"}),
    "impulse": (["purchase", "impulse"], {"inventory", "rules", "purchases", "memory"}),
    "behavior": (["behavior"], {"behavior", "memory"}),
    "growth": (["growth"], {"growth", "practice", "review", "memory", "reflection"}),
    "analyze_personal_problem": (["maslow", "fogg"], ALL),
    "listen": (["core"], set()),
    "general": ([], set()),
}


class Index:
    """Bounded process-local metadata. Never cache personal content or message text."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.entries = OrderedDict()
        self.lock = RLock()

    def put(self, key, value):
        with self.lock:
            self.entries[key] = (self.clock(), value)
            self.entries.move_to_end(key)
            while len(self.entries) > 512:
                self.entries.popitem(last=False)

    def get(self, key):
        with self.lock:
            stamp, value = self.entries.get(key, (0, None))
            if self.clock() - stamp >= 900:
                self.entries.pop(key, None)
                return None
            return value


def read_domain(c, domain, req, sensitive):
    query = adaptive.Context(
        purpose=req.intent,
        domains=[domain],
        authorized_domains=[domain],
        sensitive_confirmed=sensitive,
        query=req.query,
        topic=req.topic if domain == "reflection" else None,
        offset=req.offset,
        limit=req.limit,
    )
    return adaptive.context_rows(c, query, refs=req.refs if req.layer >= 3 else [], entry=True)


def guidance_for(req):
    names = list(ROUTES[req.intent][0])
    if req.intent not in ("general", "listen"):
        names.extend(req.requested_guidance)
        if req.complexity == "high" and req.intent == "analyze_personal_problem":
            names.extend(d for d in req.domains if d in ("growth", "behavior", "review"))
    modules, missing = {}, []
    for name in dict.fromkeys(names):
        try:
            for item in guidance.resolve([name], limit=50)["modules"]:
                modules[item["name"]] = item
        except (ValueError, OSError):
            missing.append(name)
    return modules, missing


class Entry:
    def __init__(self, path):
        self.path = path
        self.traces = Index()

    def explain(self, req, grant):
        if not grant or not grant.explain or self.traces.get(req.trace_id) != grant:
            raise ValueError("无法核实该调用")
        row = self.store.lookup(req.trace_id)
        if not row:
            raise ValueError("无法核实该调用")
        forms = {"reuse": "client_reused", "full": "body_returned", "method": "body_returned"}
        records = [
            dict(
                name=m["name"],
                revision=m["revision"],
                delivery_mode=forms.get(m["form"], "resolved"),
                expansion_reason=row["expand_reason"],
            )
            for m in row["guidance_modules"]
        ]
        return dict(
            trace_id=req.trace_id,
            tool_name=row["tool"],
            timestamp=row["timestamp"],
            result_category=row["result"],
            domains=row["context_domains"],
            guidance_records=records,
            data_scope_summary={"domain": row["domain"]},
            audit_status="partial" if row["partial_failures"] else "complete",
            verification_boundary="只核实工具返回，无法验证回答采用了哪些内容。",
        )

    def query(self, req, grant):
        modules, missing = guidance_for(req)
        if req.intent == "general":
            return dict(
                modules=[],
                verified_facts=[],
                reported_facts=req.user_facts,
                hypotheses=req.hypotheses,
                domain_status={d: "skipped" for d in req.domains},
                intervention_level="P0",
                partial=False,
                has_more=False,
                suggested_queries=[],
            )
        purpose = ROUTES[req.intent][1]
        requested = set(req.domains)
        candidates = set()
        if req.constraints.allow_cross_domain and purpose and os.getenv("LIFE_ASSOCIATIONS", "1") != "0":
            candidates = {d for m in modules.values() for d in m.get("related_domains", [])}
            requested.update(candidates.intersection(req.related_domains))
        allowed = (
            set(grant.domains)
            if grant and (grant.purposes is None or req.intent in grant.purposes)
            else set()
        )
        if req.authorized_domains is not None:
            allowed.intersection_update(req.authorized_domains)
        allowed.intersection_update(requested)
        allowed.intersection_update(purpose | candidates.intersection(req.related_domains))
        sensitive = bool(grant and grant.sensitive and req.constraints.sensitive_confirmed)
        statuses = {d: "not_authorized" for d in sorted(requested - allowed)}
        facts, conflicts, pages = [], [], {}
        gaps = ["guidance:" + n for n in missing]
        if req.constraints.skip_today:
            conflicts.append("本轮跳过，不建议执行，也不修改长期安排")
        if req.hypotheses:
            conflicts.append("假设尚未验证，不能推断因果")
        if "behavior" in requested:
            conflicts.append("仅按已核实的有效阶段与候选行动，不使用过期记忆")
        if "memory" in requested and not sensitive:
            conflicts.append("仅限非敏感范围")
        level = "P0" if req.intent == "listen" or req.current_preference == "listen" else "P1"
        if req.intervention and req.intervention.mode != "explicit":
            level = "P0"
        if (
            req.intent == "listen"
            or req.current_preference == "listen"
            or (req.intervention and req.intervention.mode == "listen")
        ):
            allowed.clear()
            level = "P0"
            statuses = {d: "skipped" for d in requested}
        if allowed:
            with closing(connect(self.path)) as c:
                c.execute("PRAGMA query_only=ON")
                c.execute("BEGIN")
                for domain in sorted(allowed):
                    if domain == "behavior" and req.constraints.skip_today:
                        statuses[domain] = "skipped"
                        continue
                    if req.layer == 1 and domain in ("memory", "reflection", "practice", "review"):
                        statuses[domain] = "deferred"
                        continue
                    for attempt in range(2):
                        try:
                            rows = read_domain(c, domain, req, sensitive)
                        except (TimeoutError, sqlite3.OperationalError) as exc:
                            if not attempt and (
                                isinstance(exc, TimeoutError)
                                or getattr(exc, "sqlite_errorcode", None) in (5, 6)
                            ):
                                continue
                            statuses[domain] = "unavailable"
                            gaps.append(domain)
                            break
                        else:
                            self.add_rows(req, domain, rows, facts, statuses, pages, 48000)
                            break
                item = req.intervention
                if (
                    item
                    and "reflection" in allowed
                    and req.intent != "listen"
                    and req.current_preference != "listen"
                    and not req.constraints.skip_today
                    and (
                        item.kind not in ("practice", "review")
                        or {"growth", "review", "practice"} <= allowed
                    )
                ):
                    level = check_prompt(c, item, req.today)
        pref = preference(
            facts,
            req.domains[0] if req.domains else req.intent,
            "listen" if req.intent == "listen" else req.current_preference,
        )
        if req.constraints.skip_today or (pref and pref["content"] == "listen"):
            level = "P0"
        if pages.get("memory") is not None and pref and pref["source"] != "current":
            pref = None
        gap = None
        if (
            req.layer == 4
            and req.gap
            and req.intent != "general"
            and level != "P0"
            and os.getenv("LIFE_PROACTIVE", "1") != "0"
        ):
            # A client-supplied count never establishes persistence or consent.
            gap = gap_action(
                req.gap.model_copy(update={"occurrences": 1, "proposal_authorized": False}), allowed
            )
        goals = [r for r in facts if r["domain"] == "growth"]
        patterns = [r["ref"] for r in facts if "evidence_state" in r["details"]]
        for row in facts:
            if row["details"].get("evidence_state") == "contested":
                conflicts.append("存在反例，需重评：" + row["ref"])
        fallback = {
            "rules": "rules",
            "inventory": "inventory",
            "behavior": "behavior_candidates",
            "growth": "get_growth_goal",
            "practice": "get_growth_review",
            "review": "get_growth_review",
            "purchases": "purchase_records",
            "reflection": "get_personal_context",
            "memory": "get_personal_context",
        }
        followups = sorted(
            {
                fallback[k]
                for k, v in statuses.items()
                if v in ("not_authorized", "deferred", "unavailable", "incomplete")
            }
        )
        if not grant:
            for module in modules.values():
                module["body"] = module["body"].split("## 案例")[0].strip()
                module["detail"] = "method"
        result = dict(
            modules=list(modules.values()),
            reported_facts=req.user_facts,
            user_needs=req.user_needs,
            hypotheses=req.hypotheses,
            reported_summary=req.summary,
            verified_facts=facts,
            conflicts=conflicts,
            personal_patterns=patterns,
            current_goal=goals[0]["ref"] if goals else None,
            preference=pref,
            intervention_level=level,
            gap_action=gap,
            suggested_queries=followups,
            missing_information=gaps,
            domain_status=statuses,
            next_offsets=pages,
            has_more=bool(pages),
            constraints=[
                "只读",
                "未查完不判空",
                "未核实不下结论",
                "后续查询需独立授权",
                "主动提示前须由授权写工具去重",
            ],
            partial=bool(gaps or pages or requested - allowed or "deferred" in statuses.values()),
        )

        # A shared tunnel returns methods only. Suggest the independently
        # authorized lookup without reading any history in this request.
        if (not grant and level != "P0" and "memory" in purpose
                and (req.authorized_domains is None or "memory" in req.authorized_domains)):
            result["constraints"].append(
                "这里仅返回方法，不代表没有个人案例。为具体个人情境给建议时，若过往经历可能改变方案，"
                "在用户允许且已获独立授权时，先调用 search_cases 查询个人经历。"
                "keywords 用具体地点、物品或可跨活动的主题（如出行、准备），未命中可用具体地点或事物名再查。"
                "仅将相关经历应用于当前建议，区分实际结果和未验证设想。用户拒绝时跳过。"
            )
        if req.intent in ("growth", "behavior", "review") and not req.constraints.skip_today:
            result["constraints"].append(
                "仅当涉及屏幕时间且用户明确同意时，另查 get_personal_context 的 memory，"
                "tag=screen-time、sensitive_confirmed=true，单日 query 用 YYYY-MM-DD。数据缺失不推断。")
        if req.intent in ("growth", "behavior", "review") and not req.constraints.skip_today:
            result["constraints"].append(
                "涉及睡眠或活动且用户单独允许读取健康摘要时，使用 get_personal_context 的 memory，"
                "tag=health-daily、sensitive_confirmed=true。睡眠按醒来日，与前一晚屏幕记录分开核对。")
        if req.intent == "review" and "review" in modules:
            result["constraints"].append(
                "本轮复盘方法已返回，不要用 get_guidance 重读这些模块。"
                "仅补读缺失模块或确需的案例，个人记录仍需另行核实。"
            )
        return result

    @staticmethod
    def add_rows(req, domain, rows, facts, statuses, pages, budget):
        statuses[domain] = "available" if rows else "empty"
        for index, row in enumerate(rows):
            details = row["details"]
            if domain == "memory":
                if details.get("evidence_state") == "contested":
                    row["category"] = "contested"
                if req.layer < 3:
                    for k in ("evidence", "related_ids", "tags", "association"):
                        details.pop(k, None)
            if domain == "reflection" and req.layer < 3:
                row["details"] = {
                    k: details[k] for k in ("topic", "signal", "level", "muted") if k in details
                }
            if len(json.dumps(row, ensure_ascii=False).encode()) > budget // 2:
                row["details"] = {"summary_only": True}
                row["detail_unavailable"] = True
            if index == req.limit or len(json.dumps(facts + [row], ensure_ascii=False).encode()) > budget:
                statuses[domain] = "incomplete"
                pages[domain] = req.offset + index
                break
            row["ref"] = domain + ":" + row["id"]
            row["verification"] = "record_only"
            facts.append(row)
