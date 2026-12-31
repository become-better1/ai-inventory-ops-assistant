"""Phase-1 local entry audit for MCPServer tool calls.

Records strictly whitelisted call metadata in an owner-only (0600) SQLite file,
attaches trace metadata to successful CallToolResult.meta without touching
structured_content, enforces 7-day retention on write and read, and exposes a
read-only lookup API and CLI.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sqlite3
import stat
import sys
import threading
import time
import urllib.parse
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult
from pydantic import ValidationError

DEFAULT_RETENTION_DAYS = 7
SECONDS_PER_DAY = 86400

AUDIT_STATUS_RECORDED = "ok"
AUDIT_STATUS_UNAVAILABLE = "unavailable"

ALLOWED_OUTCOMES: frozenset[str] = frozenset({"ok", "domain_error", "schema_rejected", "timeout", "error"})
ALLOWED_GUIDANCE_FORMS: frozenset[str] = frozenset({"full", "method", "summary", "reuse"})

_TRACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_MODULE_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_REVISION_RE = re.compile(r"^[0-9a-fA-F]{8,128}$")
_SAFE_TOKEN_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_SAFE_TOOL_RE = re.compile(r"^[a-zA-Z0-9_.:-]{1,64}$")

_TIMEOUT_TYPE_NAMES = frozenset(
    {"TimeoutError", "ReadTimeout", "ConnectTimeout", "WriteTimeout", "PoolTimeout"}
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
    trace_id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    timestamp TEXT NOT NULL,
    tool TEXT NOT NULL,
    domain TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    result TEXT NOT NULL,
    guidance_modules TEXT NOT NULL DEFAULT '[]',
    expand_reason TEXT,
    context_domains TEXT NOT NULL DEFAULT '[]',
    partial_failures TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_events_created_at
    ON events (created_at);
"""


class AuditSecurityError(PermissionError):
    """Raised when the audit database path is a symlink or has unsafe permissions."""


def _validate_stat(st: os.stat_result, *, require_writable: bool) -> None:
    if stat.S_ISLNK(st.st_mode):
        raise AuditSecurityError("Audit path must not be a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise AuditSecurityError("Audit path must be a regular file")
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise AuditSecurityError("Audit file must be owned by the current user")
    if st.st_nlink != 1:
        raise AuditSecurityError("Audit file must be a standalone file without extra hard links")
    mode = stat.S_IMODE(st.st_mode)
    if mode & 0o7177:
        raise AuditSecurityError("Audit file must restrict access to the current user (0600)")
    if require_writable:
        if mode != 0o600:
            raise AuditSecurityError("Audit file must have 0600 permissions")
    elif mode not in (0o600, 0o400):
        raise AuditSecurityError("Audit file must have owner-only permissions (0600)")


def _check_sidecars(path: Path) -> None:
    base = os.fspath(path)
    for suffix in ("-journal", "-wal", "-shm"):
        sidecar = base + suffix
        if os.path.lexists(sidecar):
            _validate_stat(os.lstat(sidecar), require_writable=False)


def _verify_existing_file(path: Path, *, require_writable: bool) -> None:
    lst = os.lstat(path)
    _validate_stat(lst, require_writable=require_writable)
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise AuditSecurityError("Refusing to open unsafe or symlink audit path") from exc
    try:
        fst = os.fstat(fd)
        _validate_stat(fst, require_writable=require_writable)
        if (fst.st_dev, fst.st_ino) != (lst.st_dev, lst.st_ino):
            raise AuditSecurityError("Audit file changed during security verification")
    finally:
        os.close(fd)
    _check_sidecars(path)


def _ensure_secure_file(path: Path) -> None:
    if os.path.lexists(path):
        _verify_existing_file(path, require_writable=True)
        return
    parent = path.parent
    if parent and not parent.exists():
        os.makedirs(parent, mode=0o700, exist_ok=True)
    flags = os.O_CREAT | os.O_EXCL | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        _verify_existing_file(path, require_writable=True)
        return
    except OSError as exc:
        raise AuditSecurityError("Failed to create secure 0600 audit file") from exc
    try:
        os.fchmod(fd, 0o600)
        _validate_stat(os.fstat(fd), require_writable=True)
    finally:
        os.close(fd)
    _check_sidecars(path)


def _sqlite_uri(path: Path, mode: str) -> str:
    abs_path = os.path.abspath(os.fspath(path))
    return f"file:{urllib.parse.quote(abs_path, safe='/')}?mode={mode}"


def _iso_utc(epoch: float) -> str:
    return (
        datetime.datetime.fromtimestamp(epoch, tz=datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    )


def _elapsed_ms(started: float) -> int:
    return max(0, int(round((time.monotonic() - started) * 1000)))


def _has_cause(exc: BaseException, target: type[BaseException]) -> bool:
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, target):
            return True
        nxt = cur.__cause__
        if nxt is None and not cur.__suppress_context__:
            nxt = cur.__context__
        cur = nxt
    return False


def _is_timeout_error(exc: BaseException) -> bool:
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, TimeoutError) or type(cur).__name__ in _TIMEOUT_TYPE_NAMES:
            return True
        nxt = cur.__cause__
        if nxt is None and not cur.__suppress_context__:
            nxt = cur.__context__
        cur = nxt
    return False


def _get_structured_content(result: CallToolResult) -> Mapping[str, Any] | None:
    sc = getattr(result, "structured_content", None)
    if sc is None:
        sc = getattr(result, "structuredContent", None)
    return sc if isinstance(sc, Mapping) else None


def _get_is_error(result: CallToolResult) -> bool:
    val = getattr(result, "is_error", None)
    if val is None:
        val = getattr(result, "isError", False)
    return bool(val)


def _attach_meta(result: CallToolResult, *, trace_id: str, audit_status: str) -> CallToolResult:
    existing = dict(result.meta) if isinstance(result.meta, Mapping) else {}
    existing["trace_id"] = trace_id
    existing["audit_status"] = audit_status
    return result.model_copy(update={"meta": existing})


def _extract_request_args(arguments: Any) -> Mapping[str, Any]:
    if not isinstance(arguments, Mapping):
        return {}
    nested = arguments.get("request")
    if isinstance(nested, Mapping):
        return nested
    return arguments


def _sanitize_guidance_modules(
    modules: Sequence[Mapping[str, Any]],
) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for mod in modules:
        if not isinstance(mod, Mapping):
            continue
        name = mod.get("name")
        revision = mod.get("revision")
        form = mod.get("form")
        if (
            isinstance(name, str)
            and _MODULE_NAME_RE.fullmatch(name)
            and isinstance(revision, str)
            and _REVISION_RE.fullmatch(revision)
            and isinstance(form, str)
            and form in ALLOWED_GUIDANCE_FORMS
        ):
            cleaned.append({"name": name, "revision": revision, "form": form})
    return cleaned


def _extract_guidance_modules(
    payload: Mapping[str, Any], req_args: Mapping[str, Any]
) -> list[dict[str, str]]:
    raw_modules = payload.get("modules")
    if not isinstance(raw_modules, Sequence) or isinstance(raw_modules, (str, bytes)):
        return []
    req_detail = payload.get("detail")
    if req_detail not in ("full", "method", "summary"):
        req_detail = req_args.get("detail")
    out: list[dict[str, str]] = []
    for mod in raw_modules:
        if not isinstance(mod, Mapping):
            continue
        name = mod.get("name")
        revision = mod.get("revision")
        if not (
            isinstance(name, str)
            and _MODULE_NAME_RE.fullmatch(name)
            and isinstance(revision, str)
            and _REVISION_RE.fullmatch(revision)
        ):
            continue
        if mod.get("reuse_full") is True or mod.get("reuse") is True:
            form = "reuse"
        elif isinstance(mod.get("form"), str) and mod["form"] in ALLOWED_GUIDANCE_FORMS:
            form = mod["form"]
        elif "body" not in mod or mod.get("body") is None:
            form = "summary"
        elif mod.get("detail") == "method" or req_detail == "method":
            form = "method"
        else:
            form = "full"
        out.append({"name": name, "revision": revision, "form": form})
    return out


class AuditStore:
    """Local owner-only (0600) SQLite store for whitelisted MCP call audit records."""

    def __init__(
        self,
        path: str | Path,
        *,
        retention_days: int = DEFAULT_RETENTION_DAYS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if type(retention_days) is not int or retention_days < 1:
            raise ValueError("retention_days must be a positive integer")
        self.path = Path(path)
        self.retention_days = retention_days
        self.retention_seconds = retention_days * SECONDS_PER_DAY
        self._clock: Callable[[], float] = clock if clock is not None else time.time
        self._lock = threading.Lock()

    def _connect_readonly(self) -> sqlite3.Connection:
        conn = sqlite3.connect(_sqlite_uri(self.path, "ro"), uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 2000")
        return conn

    def _connect_readwrite(self) -> sqlite3.Connection:
        conn = sqlite3.connect(_sqlite_uri(self.path, "rw"), uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute("PRAGMA busy_timeout = 2000")
        return conn

    def record(
        self,
        *,
        trace_id: str,
        tool: str,
        domain: str,
        duration_ms: int,
        result_code: str,
        guidance_modules: Sequence[Mapping[str, Any]] = (),
        expand_reason: str | None = None,
        context_domains: Sequence[str] = (),
        partial_failures: Mapping[str, str] | None = None,
        now: float | None = None,
    ) -> None:
        if not isinstance(trace_id, str) or not _TRACE_ID_RE.fullmatch(trace_id):
            raise ValueError("trace_id must be a 32-character lowercase hex UUID")
        safe_tool = tool if isinstance(tool, str) and _SAFE_TOOL_RE.fullmatch(tool) else "unknown"
        safe_domain = domain if isinstance(domain, str) and _SAFE_TOKEN_RE.fullmatch(domain) else "unknown"
        safe_result_code = result_code if result_code in ALLOWED_OUTCOMES else "error"
        safe_duration = max(0, int(duration_ms))
        safe_modules = _sanitize_guidance_modules(guidance_modules)
        safe_reason = (
            expand_reason
            if isinstance(expand_reason, str) and _SAFE_TOKEN_RE.fullmatch(expand_reason)
            else None
        )
        safe_domains: list[str] = []
        for dom in context_domains:
            if isinstance(dom, str) and _SAFE_TOKEN_RE.fullmatch(dom) and dom not in safe_domains:
                safe_domains.append(dom)
        safe_failures: dict[str, str] = {}
        if isinstance(partial_failures, Mapping):
            for dom, kind in partial_failures.items():
                if isinstance(dom, str) and _SAFE_TOKEN_RE.fullmatch(dom):
                    safe_failures[dom] = "timeout" if kind == "timeout" else "error"

        created_at = float(self._clock() if now is None else now)
        cutoff = created_at - self.retention_seconds
        timestamp = _iso_utc(created_at)

        with self._lock:
            _ensure_secure_file(self.path)
            conn = self._connect_readwrite()
            try:
                with conn:
                    conn.executescript(_SCHEMA_SQL)
                    conn.execute("DELETE FROM events WHERE created_at <= ?", (cutoff,))
                    conn.execute(
                        """
                        INSERT INTO events (
                            trace_id, created_at, timestamp, tool, domain,
                            duration_ms, result, guidance_modules,
                            expand_reason, context_domains, partial_failures
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            trace_id,
                            created_at,
                            timestamp,
                            safe_tool,
                            safe_domain,
                            safe_duration,
                            safe_result_code,
                            json.dumps(safe_modules, separators=(",", ":")),
                            safe_reason,
                            json.dumps(safe_domains, separators=(",", ":")),
                            json.dumps(safe_failures, separators=(",", ":")),
                        ),
                    )
            finally:
                conn.close()
            _verify_existing_file(self.path, require_writable=True)

    def lookup(self, trace_id: str, *, now: float | None = None) -> dict[str, Any] | None:
        """Read-only lookup by trace_id. Returns None if missing or expired."""
        if not isinstance(trace_id, str) or not _TRACE_ID_RE.fullmatch(trace_id):
            return None
        if not os.path.lexists(self.path):
            return None
        _verify_existing_file(self.path, require_writable=False)

        current = float(self._clock() if now is None else now)
        cutoff = current - self.retention_seconds

        conn = self._connect_readonly()
        try:
            try:
                row = conn.execute(
                    """
                    SELECT trace_id, timestamp, tool, domain, duration_ms, result,
                           guidance_modules, expand_reason, context_domains, partial_failures
                    FROM events
                    WHERE trace_id = ? AND created_at > ?
                    """,
                    (trace_id, cutoff),
                ).fetchone()
            except sqlite3.OperationalError:
                return None
        finally:
            conn.close()

        if row is None:
            return None
        return {
            "trace_id": row["trace_id"],
            "timestamp": row["timestamp"],
            "tool": row["tool"],
            "domain": row["domain"],
            "duration_ms": row["duration_ms"],
            "result": row["result"],
            "guidance_modules": json.loads(row["guidance_modules"]),
            "expand_reason": row["expand_reason"],
            "context_domains": json.loads(row["context_domains"]),
            "partial_failures": json.loads(row["partial_failures"]),
        }

    def prune(self, *, now: float | None = None) -> int:
        """Delete expired audit records and return the number of rows removed."""
        with self._lock:
            if not os.path.lexists(self.path):
                return 0
            _verify_existing_file(self.path, require_writable=True)
            current = float(self._clock() if now is None else now)
            cutoff = current - self.retention_seconds
            conn = self._connect_readwrite()
            try:
                with conn:
                    try:
                        cur = conn.execute("DELETE FROM events WHERE created_at <= ?", (cutoff,))
                        return cur.rowcount if cur.rowcount >= 0 else 0
                    except sqlite3.OperationalError:
                        return 0
            finally:
                conn.close()


class AuditedServer(MCPServer):
    """MCPServer subclass that audits tool calls at the public call_tool boundary."""

    def __init__(
        self,
        *args: Any,
        audit_path: str | Path,
        tool_names: Collection[str],
        retention_days: int = DEFAULT_RETENTION_DAYS,
        clock: Callable[[], float] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._audit_store = AuditStore(audit_path, retention_days=retention_days, clock=clock)
        self._allowed_tools: frozenset[str] = frozenset(
            n for n in tool_names if isinstance(n, str) and _SAFE_TOOL_RE.fullmatch(n)
        )

    def _infer_domain(self, tool_name: str) -> str:
        if tool_name == "unknown":
            return "unknown"
        lower = tool_name.lower()
        if "guidance" in lower:
            return "guidance"
        if lower == "search_cases" or "personal_context" in lower or "context" in lower:
            return "personal_context"
        if "review" in lower:
            return "review"
        if "growth" in lower or "goal" in lower:
            return "growth"
        if "behavior" in lower or "routine" in lower:
            return "behavior"
        if "memory" in lower or "memories" in lower:
            return "memory"
        if "reflection" in lower:
            return "reflection"
        if any(k in lower for k in ("purchase", "order", "rule", "spending", "return")):
            return "purchase"
        if any(k in lower for k in ("item", "inventory", "quantity", "move", "room")):
            return "inventory"
        return "general"

    def _safe_record(
        self,
        *,
        trace_id: str,
        tool: str,
        domain: str,
        duration_ms: int,
        result_code: str,
        guidance_modules: Sequence[Mapping[str, Any]] = (),
        expand_reason: str | None = None,
        context_domains: Sequence[str] = (),
        partial_failures: Mapping[str, str] | None = None,
    ) -> bool:
        try:
            self._audit_store.record(
                trace_id=trace_id,
                tool=tool,
                domain=domain,
                duration_ms=duration_ms,
                result_code=result_code,
                guidance_modules=guidance_modules,
                expand_reason=expand_reason,
                context_domains=context_domains,
                partial_failures=partial_failures,
            )
            return True
        except Exception:
            return False

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Any = None,
    ) -> Any:
        import life_entry
        grant = None
        if getattr(self, 'grant_provider', None) is not None:
            try:
                grant = life_entry.effective(self.grant_provider(context))
            except Exception:
                grant = None
        # A configured provider failing closed must not switch to legacy trust.
        if getattr(self, 'grant_provider', None) is not None and grant is None:
            grant = life_entry.Grant('', '', frozenset())
        token = life_entry.BINDING.set(grant)
        try:
            return await self._call_bound(name, arguments, context, grant)
        finally:
            life_entry.BINDING.reset(token)

    async def _call_bound(self, name, arguments, context, grant):
        trace_id = uuid.uuid4().hex
        started = time.monotonic()
        logged_tool = name if name in self._allowed_tools else "unknown"
        domain = self._infer_domain(logged_tool)

        try:
            result = await super().call_tool(name, arguments, context)
        except ToolError as exc:
            duration_ms = _elapsed_ms(started)
            if _has_cause(exc, ValidationError):
                result_code = "schema_rejected"
            elif _is_timeout_error(exc):
                result_code = "timeout"
            else:
                result_code = "error"
            self._safe_record(
                trace_id=trace_id,
                tool=logged_tool,
                domain=domain,
                duration_ms=duration_ms,
                result_code=result_code,
            )
            raise
        except Exception as exc:
            duration_ms = _elapsed_ms(started)
            result_code = "timeout" if _is_timeout_error(exc) else "error"
            self._safe_record(
                trace_id=trace_id,
                tool=logged_tool,
                domain=domain,
                duration_ms=duration_ms,
                result_code=result_code,
            )
            raise

        duration_ms = _elapsed_ms(started)
        if not isinstance(result, CallToolResult):
            self._safe_record(
                trace_id=trace_id,
                tool=logged_tool,
                domain=domain,
                duration_ms=duration_ms,
                result_code="ok",
            )
            return result

        sc = _get_structured_content(result)
        is_error = _get_is_error(result)
        result_code = (
            "domain_error" if is_error or (isinstance(sc, Mapping) and sc.get("ok") is False) else "ok"
        )

        guidance_modules: list[dict[str, str]] = []
        expand_reason: str | None = None
        context_domains: list[str] = []
        partial_failures: dict[str, str] = {}

        if result_code == "ok" and isinstance(sc, Mapping):
            try:
                payload = sc.get("data") if isinstance(sc.get("data"), Mapping) else sc
                req_args = _extract_request_args(arguments)
                if logged_tool in ("get_guidance","get_life_guidance"):
                    if logged_tool == "get_life_guidance":
                        context_domains = [k for k,v in payload["domain_status"].items()
                                           if v in ("available","empty","unchanged","incomplete")]
                        if payload.get("partial"):
                            partial_failures["entry"] = "partial"
                    guidance_modules = _extract_guidance_modules(payload, req_args)
                    requested = req_args.get("names", req_args.get("requested_guidance", []))
                    expand_reason = (
                        "dependency"
                        if any(m["name"] not in requested for m in guidance_modules)
                        else "direct"
                    )
                elif logged_tool == "search_cases":
                    context_domains = ["memory"] if payload.get("matches") or payload.get("topics") else []
                elif logged_tool == "get_personal_context":
                    context_domains = sorted({item["domain"] for item in payload["items"]})
            except Exception:
                return _attach_meta(result, trace_id=trace_id, audit_status=AUDIT_STATUS_UNAVAILABLE)

        recorded = self._safe_record(
            trace_id=trace_id,
            tool=logged_tool,
            domain=domain,
            duration_ms=duration_ms,
            result_code=result_code,
            guidance_modules=guidance_modules,
            expand_reason=expand_reason,
            context_domains=context_domains,
            partial_failures=partial_failures,
        )
        if recorded and grant and grant.explain and hasattr(self, 'life_entry'):
            self.life_entry.traces.put(trace_id, grant)
        audit_status = AUDIT_STATUS_RECORDED if recorded else AUDIT_STATUS_UNAVAILABLE
        try:
            return _attach_meta(result, trace_id=trace_id, audit_status=audit_status)
        except Exception:
            return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline read-only inspection and cleanup for Phase-1 MCP entry audit logs."
    )
    parser.add_argument("--db", required=True, help="Path to the 0600 audit SQLite file.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--trace", help="Trace ID (32-char lowercase hex) to inspect read-only.")
    action.add_argument(
        "--prune", action="store_true", help="Delete records older than the retention window."
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        store = AuditStore(args.db)
        if args.trace is not None:
            record = store.lookup(args.trace)
            if record is None:
                print("Audit record not found or expired; cannot verify.", file=sys.stderr)
                return 1
            print(json.dumps(record, ensure_ascii=False, indent=2))
            return 0
        print(json.dumps({"pruned": store.prune()}))
        return 0
    except AuditSecurityError as exc:
        print(f"Security error: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"Invalid argument: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
