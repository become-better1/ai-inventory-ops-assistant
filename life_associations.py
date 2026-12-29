from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Attitude = Literal["neutral", "accepted", "denied"]
LOW_RISK_TRIALS: frozenset[str] = frozenset({"brief", "detailed"})
MIN_INDEPENDENT_SUPPORTS = 2


class Association(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    left: str = Field(max_length=160)
    right: str = Field(max_length=160)
    situation: str = Field(default="", max_length=360)
    supports: list[str] = Field(default_factory=list, max_length=16)
    counterexamples: list[str] = Field(default_factory=list, max_length=16)
    attitude: Attitude = "neutral"
    expired: bool = False

    @field_validator("left", "right")
    @classmethod
    def _non_empty_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must be non-empty")
        return value

    @field_validator("supports", "counterexamples")
    @classmethod
    def _non_empty_ids(cls, value: list[str]) -> list[str]:
        if any(not item.strip() or len(item) > 128 for item in value):
            raise ValueError("source IDs must be non-empty")
        return value


def _unique_ids(ids: list[str]) -> set[str]:
    return {item.strip() for item in ids if item.strip()}


def evidence_state(a: Association) -> str:
    if a.attitude == "denied":
        return "denied"
    if a.expired:
        return "expired"
    if _unique_ids(a.counterexamples):
        return "contested"
    support_count = len(_unique_ids(a.supports))
    if support_count >= MIN_INDEPENDENT_SUPPORTS:
        return "supported"
    if support_count == 1:
        return "unverified"
    return "general"


def eligible(a: Association) -> bool:
    return evidence_state(a) == "supported"


def preference(
    rows: list[dict[str, Any]],
    domain: str,
    current: str | None = None,
) -> dict[str, str] | None:
    if current is not None and current.strip():
        return {"content": current.strip(), "source": "current"}

    target = domain.strip()
    domain_pref: str | None = None
    global_pref: str | None = None
    domain_trial: str | None = None
    global_trial: str | None = None

    for row in rows:
        if "domain" in row and row["domain"] != "memory":
            continue
        details = row.get("details")
        if not isinstance(details, dict) or details.get("kind") != "preference":
            continue

        scope = details.get("scope")
        if not isinstance(scope, str):
            continue
        scope = scope.strip()
        is_domain = bool(target) and target != "global" and scope == target
        is_global = scope == "global"
        if not (is_domain or is_global):
            continue

        content = details.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        content = content.strip()

        status = details.get("status")
        source = details.get("source")

        if status == "confirmed":
            if is_domain and domain_pref is None:
                domain_pref = content
            elif is_global and global_pref is None:
                global_pref = content
        elif status == "pending" and source == "inference" and content in LOW_RISK_TRIALS:
            if is_domain and domain_trial is None:
                domain_trial = content
            elif is_global and global_trial is None:
                global_trial = content

    if domain_pref is not None:
        return {"content": domain_pref, "source": "domain"}
    if global_pref is not None:
        return {"content": global_pref, "source": "global"}
    if domain_trial is not None:
        return {"content": domain_trial, "source": "trial"}
    if global_trial is not None:
        return {"content": global_trial, "source": "trial"}
    return None
