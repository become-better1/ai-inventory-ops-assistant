from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

InterventionMode = Literal["listen", "explicit", "proactive", "analyze"]
InterventionLevel = Literal["P0", "P1", "P2", "P3"]

AUTHORIZED_DOMAINS: frozenset[str] = frozenset(
    {
        "inventory",
        "rules",
        "behavior",
        "growth",
        "practice",
        "review",
        "memory",
    }
)
REPEAT_GAP_THRESHOLD: int = 2


def _require_non_blank(value: str) -> str:
    if not value.strip() or len(value) > 160:
        raise ValueError("must not be blank")
    return value


class Intervention(BaseModel):
    """Pure intervention decision request (strict, no extra fields)."""

    model_config = ConfigDict(strict=True, extra="forbid")

    mode: InterventionMode
    event_key: str = Field(min_length=1, max_length=160)
    kind: str = Field(min_length=1, max_length=160)
    topic: str = Field(default="general", min_length=1)
    stage_confirmed: bool = False
    resistance: bool = False
    repeated_failure: bool = False
    willing: bool = True

    @field_validator("event_key", "kind", "topic")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        return _require_non_blank(value)


class Gap(BaseModel):
    """Pure capability/data gap evaluation request (strict, no extra fields)."""

    model_config = ConfigDict(strict=True, extra="forbid")

    topic: str = Field(min_length=1, max_length=160)
    missing_data: str = Field(min_length=1, max_length=160)
    relevant_sources: list[str] = Field(default_factory=list)
    used_sources: Optional[list[str]] = None
    blocks_judgment: bool = False
    occurrences: int = Field(default=1, ge=1)
    proposal_authorized: bool = False
    benefit: str = Field(default="", max_length=360)
    required_permission: str = Field(default="", max_length=360)
    acceptance_criteria: str = Field(default="", max_length=360)

    @field_validator("topic", "missing_data")
    @classmethod
    def _validate_required_text(cls, value: str) -> str:
        return _require_non_blank(value)

    @field_validator("relevant_sources", "used_sources")
    @classmethod
    def _validate_sources(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        if value is None:
            return None
        if len(value) > 16:
            raise ValueError("too many sources")
        for item in value:
            _require_non_blank(item)
        return value


def dedup_key(req: Intervention) -> tuple[str, str, str]:
    """Canonical deduplication tuple (topic, event_key, kind) for controller use."""
    if not isinstance(req, Intervention):
        raise TypeError("req must be an Intervention")
    return (req.topic.strip(), req.event_key.strip(), req.kind.strip())


def decide(
    req: Intervention,
    *,
    muted: bool,
    duplicate: bool,
    eligible: bool,
) -> InterventionLevel:
    """Decide graded intervention level P0/P1/P2/P3 without side effects.

    - listen: always P0 (passive observation).
    - explicit: answers regardless of mute/duplicate/eligibility without lifting mute.
    - proactive: strictly requires eligible, not muted, not duplicate, and willing.
    - analyze: honors mute/willingness; escalates to P3 only when stage_confirmed
      and repeated_failure hold (deep counterexample/resistance review, no auto goal switch).
    """
    if not isinstance(req, Intervention):
        raise TypeError("req must be an Intervention")
    if not (type(muted) is bool and type(duplicate) is bool and type(eligible) is bool):
        raise TypeError("muted, duplicate, and eligible must be bool")

    if req.mode == "listen":
        return "P0"

    if req.mode == "explicit":
        return "P1"

    if req.mode == "proactive":
        if muted or duplicate or not eligible or not req.willing:
            return "P0"
        if req.stage_confirmed and req.repeated_failure and not req.resistance:
            return "P2"
        return "P1"

    # mode == "analyze"
    if muted or not req.willing:
        return "P0"
    if req.stage_confirmed and req.repeated_failure:
        return "P3"
    if req.stage_confirmed or req.resistance or req.repeated_failure:
        return "P2"
    return "P1"


def gap_action(gap: Gap, allowed: set[str]) -> dict[str, Any]:
    """Evaluate how to handle a data/capability gap using authorized domains only.

    Never connects devices and never executes deployments.
    """
    if not isinstance(gap, Gap):
        raise TypeError("gap must be a Gap")
    if not isinstance(allowed, (set, frozenset)) or not all(isinstance(item, str) for item in allowed):
        raise TypeError("allowed must be a set of str")

    authorized_allowed = AUTHORIZED_DOMAINS.intersection(allowed)
    usable_sources = sorted(authorized_allowed.intersection(gap.relevant_sources))

    if not gap.blocks_judgment:
        return {
            "action": "proceed_with_uncertainty",
            "use_sources": usable_sources,
            "keep_uncertainty": True,
            "request_supplement": False,
            "supplement_target": None,
            "connect_device": False,
            "deploy": False,
            "proposal": None,
        }

    if usable_sources:
        unchecked = sorted(set(usable_sources).difference(gap.used_sources or []))
        if unchecked:
            return {
                "action": "use_authorized_sources",
                "use_sources": unchecked,
                "keep_uncertainty": True,
                "request_supplement": False,
                "supplement_target": None,
                "connect_device": False,
                "deploy": False,
                "proposal": None,
            }

    if gap.occurrences < REPEAT_GAP_THRESHOLD:
        return {
            "action": "request_supplement",
            "use_sources": usable_sources,
            "keep_uncertainty": True,
            "request_supplement": True,
            "supplement_target": gap.missing_data,
            "connect_device": False,
            "deploy": False,
            "proposal": None,
        }

    if not gap.proposal_authorized or not usable_sources:
        return {
            "action": "await_authorization",
            "use_sources": usable_sources,
            "keep_uncertainty": True,
            "request_supplement": False,
            "supplement_target": None,
            "connect_device": False,
            "deploy": False,
            "proposal": None,
        }

    benefit = gap.benefit.strip() or f"补足{gap.missing_data}以支持{gap.topic}效果判断"
    required_permission = gap.required_permission.strip() or f"授权提供或导入{gap.missing_data}"
    acceptance_criteria = (
        gap.acceptance_criteria.strip() or f"后续复盘可基于{gap.missing_data}明确评估{gap.topic}效果"
    )

    return {
        "action": "propose_review",
        "use_sources": usable_sources,
        "keep_uncertainty": True,
        "request_supplement": False,
        "supplement_target": None,
        "connect_device": False,
        "deploy": False,
        "proposal": {
            "status": "pending_review",
            "topic": gap.topic,
            "missing_data": gap.missing_data,
            "occurrences": gap.occurrences,
            "sources": usable_sources,
            "benefit": benefit,
            "required_permission": required_permission,
            "acceptance_criteria": acceptance_criteria,
            "connect_device": False,
            "deploy": False,
        },
    }


def check_prompt(c, req, today):
    """Recheck persisted refusal and a 24-hour claim in the caller's transaction."""
    import os
    from growth import current, eligibility

    topic, event, kind = dedup_key(req)
    last = c.execute(
        """SELECT signal FROM reflections WHERE topic=? AND is_void=0
                        AND signal IN ('resume','decline') ORDER BY created_at DESC,rowid DESC LIMIT 1""",
        (topic,),
    ).fetchone()
    muted = bool(last and last[0] == "decline")
    if req.mode != "proactive":
        return decide(req, muted=muted, duplicate=False, eligible=False)
    if os.getenv("LIFE_PROACTIVE", "1") == "0" or not req.stage_confirmed or req.resistance:
        return "P0"
    duplicate = c.execute(
        """SELECT 1 FROM reflections WHERE topic=? AND is_void=0
        AND json_extract(payload,'$.event_key')=? AND json_extract(payload,'$.kind')=?
        AND julianday(created_at)>julianday('now','-1 day') LIMIT 1""",
        (topic, event, kind),
    ).fetchone()
    eligible = True
    if kind in ("practice", "review"):
        goal = current(c)
        eligible = bool(today and goal and eligibility(c, goal, today, True)[kind])
    level = decide(req, muted=muted, duplicate=bool(duplicate), eligible=eligible)
    return "P2" if level != "P0" else "P0"


def merge_gap(w, req, data, muted):
    """Collapse independent, authorized reports into one reviewable suggestion."""
    import json
    import os
    from transactions import dump

    gap = req.gap
    if not gap.blocks_judgment or not req.evidence:
        raise ValueError("A blocking gap needs evidence references")
    key = (req.topic.strip(), req.signal, gap.missing_data.strip(), req.target)
    existing = w.c.execute(
        """SELECT id,payload FROM reflections WHERE topic=? AND signal=?
        AND json_extract(payload,'$.missing_data')=? AND json_extract(payload,'$.target')=?
        AND is_void=0 ORDER BY created_at DESC,rowid DESC LIMIT 1""",
        key,
    ).fetchone()
    old = json.loads(existing["payload"]) if existing else {}
    refs = list(dict.fromkeys(e.strip() for e in req.evidence))
    prior = old.get("evidence", [])
    # Keep a bounded evidence history. At capacity, stop upgrading instead of
    # forgetting old references and later mistaking them for new observations.
    combined = list(dict.fromkeys(prior + refs))[:128]
    count = old.get("occurrences", 0) + int(len(combined) > len(prior))
    data.update(missing_data=key[2], occurrences=count, evidence=combined)
    if not muted and count >= 2 and gap.proposal_authorized and os.getenv("LIFE_PROACTIVE", "1") != "0":
        data["draft"] = dict(
            status="pending_review",
            why=req.observed,
            benefit=gap.benefit or req.expected,
            change=req.suggestion or key[2],
            permission=gap.required_permission or "需另行授权",
            risk="先核对数据隐私和必要性，禁止自动接入",
            acceptance=gap.acceptance_criteria or req.expected,
            evidence=data["evidence"],
        )
    if existing:
        if "draft" in old and "draft" not in data:
            data["draft"] = old["draft"]
        w.update("reflections", existing["id"], {"payload": dump(data)})
        return existing["id"]
