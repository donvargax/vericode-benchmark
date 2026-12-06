"""Per-request token accounting from an arm's session JSONL directory.

Only assistant ``message.usage`` records count as per-request tokens.  OMP's
separate ``model_usage`` records are auxiliary calls and are reported apart.
Every number here is derived from parsed fields; malformed, oversized,
truncated, duplicated, or missing content never raises.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

__all__ = [
    "Usage",
    "SessionFileReport",
    "Accounting",
    "parse_session_file",
    "account",
    "tolerance_ok",
]

MAX_LINE_BYTES = 8 * 1024 * 1024
MAX_ERRORS = 100
TOLERANCE = 0.01


@dataclass(frozen=True)
class Usage:
    """One parsed usage object, all token counts non-negative integers."""

    input: int
    output: int
    cache_read: int
    cache_write: int
    total_tokens: int
    cost_total: float | None

    @property
    def components(self) -> int:
        return self.input + self.output + self.cache_read + self.cache_write


@dataclass
class SessionFileReport:
    path: str
    session_id: str | None = None
    parent_session: str | None = None
    assistant_messages: int = 0
    auxiliary_requests: int = 0
    tool_calls: int = 0
    turns: int = 0
    tokens: int = 0
    component_tokens: int = 0
    context_tokens: int = 0
    covered_request_tokens: int = 0
    context_mismatches: int = 0
    context_snapshots: int = 0
    auxiliary_tokens: int = 0
    auxiliary_component_tokens: int = 0
    auxiliary_cost_usd: float | None = None
    cost_usd: float | None = None
    cost_missing: int = 0
    requests_without_usage: int = 0
    auxiliary_without_usage: int = 0
    malformed: int = 0
    oversize: int = 0
    truncated_tail: int = 0
    duplicates: int = 0
    first_ts: str | None = None
    last_ts: str | None = None
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "session_id": self.session_id,
            "parent_session": self.parent_session,
            "assistant_messages": self.assistant_messages,
            "auxiliary_requests": self.auxiliary_requests,
            "tool_calls": self.tool_calls,
            "turns": self.turns,
            "tokens": self.tokens,
            "component_tokens": self.component_tokens,
            "context_tokens": self.context_tokens,
            "covered_request_tokens": self.covered_request_tokens,
            "context_mismatches": self.context_mismatches,
            "context_snapshots": self.context_snapshots,
            "auxiliary_tokens": self.auxiliary_tokens,
            "auxiliary_component_tokens": self.auxiliary_component_tokens,
            "auxiliary_cost_usd": self.auxiliary_cost_usd,
            "cost_usd": self.cost_usd,
            "cost_missing": self.cost_missing,
            "requests_without_usage": self.requests_without_usage,
            "auxiliary_without_usage": self.auxiliary_without_usage,
            "malformed": self.malformed,
            "oversize": self.oversize,
            "truncated_tail": self.truncated_tail,
            "duplicates": self.duplicates,
            "first_ts": self.first_ts,
            "last_ts": self.last_ts,
            "errors": list(self.errors),
        }


@dataclass
class Accounting:
    request_tokens: int = 0
    component_tokens: int = 0
    context_tokens: int = 0
    covered_request_tokens: int = 0
    context_mismatches: int = 0
    context_snapshots: int = 0
    auxiliary_tokens: int = 0
    auxiliary_component_tokens: int = 0
    auxiliary_cost_usd: float | None = None
    cost_usd: float | None = None
    cost_missing: int = 0
    requests: int = 0
    auxiliary_requests: int = 0
    tools: int = 0
    turns: int = 0
    requests_without_usage: int = 0
    auxiliary_without_usage: int = 0
    malformed: int = 0
    oversize: int = 0
    truncated_tail: int = 0
    duplicates: int = 0
    symlink_skipped: int = 0
    files: list[SessionFileReport] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    first_record_ts: str | None = None
    last_record_ts: str | None = None

    @property
    def components_ok(self) -> bool:
        return tolerance_ok(self.request_tokens, self.component_tokens)

    @property
    def context_ok(self) -> bool | None:
        if self.context_snapshots == 0:
            return None
        return (
            tolerance_ok(self.context_tokens, self.covered_request_tokens)
            and self.context_mismatches == 0
        )

    @property
    def auxiliary_components_ok(self) -> bool:
        return tolerance_ok(self.auxiliary_tokens, self.auxiliary_component_tokens)

    @property
    def complete(self) -> bool:
        return self.requests_without_usage == 0 and self.malformed == 0

    @property
    def reconciled(self) -> bool | None:
        if self.requests == 0 and self.auxiliary_requests == 0:
            return None
        return (
            self.components_ok
            and self.context_ok is not False
            and self.requests_without_usage == 0
            and self.malformed == 0
        )

    def to_dict(self) -> dict:
        return {
            "request_tokens": self.request_tokens,
            "component_tokens": self.component_tokens,
            "context_tokens": self.context_tokens,
            "covered_request_tokens": self.covered_request_tokens,
            "context_mismatches": self.context_mismatches,
            "context_snapshots": self.context_snapshots,
            "component_delta": delta(self.request_tokens, self.component_tokens),
            "context_delta": (
                None
                if self.context_ok is None
                else delta(self.context_tokens, self.covered_request_tokens)
            ),
            "components_ok": self.components_ok,
            "context_ok": self.context_ok,
            "auxiliary": {
                "tokens": self.auxiliary_tokens,
                "component_tokens": self.auxiliary_component_tokens,
                "component_delta": delta(
                    self.auxiliary_tokens, self.auxiliary_component_tokens
                ),
                "components_ok": self.auxiliary_components_ok,
                "requests": self.auxiliary_requests,
                "cost_usd": self.auxiliary_cost_usd,
                "without_usage": self.auxiliary_without_usage,
            },
            "reconciled": self.reconciled,
            "complete": self.complete,
            "cost_usd": self.cost_usd,
            "cost_missing": self.cost_missing,
            "requests": self.requests,
            "tools": self.tools,
            "turns": self.turns,
            "requests_without_usage": self.requests_without_usage,
            "malformed": self.malformed,
            "oversize": self.oversize,
            "truncated_tail": self.truncated_tail,
            "duplicates": self.duplicates,
            "symlink_skipped": self.symlink_skipped,
            "first_record_ts": self.first_record_ts,
            "last_record_ts": self.last_record_ts,
            "files": [report.to_dict() for report in self.files],
            "errors": list(self.errors),
        }


def delta(a: float, b: float) -> float:
    """Relative difference of two non-negative totals, 0 when both are 0."""
    if a < 0 or b < 0:
        raise ValueError("totals must be non-negative")
    largest = max(a, b)
    if largest == 0:
        return 0.0
    return abs(a - b) / largest


def tolerance_ok(a: float, b: float) -> bool:
    """Whether two totals agree within the documented one-percent tolerance."""
    return delta(a, b) <= TOLERANCE


def _nonneg_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _nonneg_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def _parse_usage(raw) -> Usage | None:
    if not isinstance(raw, dict):
        return None
    counts = {}
    for key in ("input", "output", "cacheRead", "cacheWrite", "totalTokens"):
        value = raw.get(key)
        if not _nonneg_int(value):
            return None
        counts[key] = value
    cost = raw.get("cost")
    cost_total = None
    if isinstance(cost, dict):
        total = cost.get("total")
        if _nonneg_number(total):
            cost_total = float(total)
    return Usage(
        input=counts["input"],
        output=counts["output"],
        cache_read=counts["cacheRead"],
        cache_write=counts["cacheWrite"],
        total_tokens=counts["totalTokens"],
        cost_total=cost_total,
    )


def _add_error(report: SessionFileReport, message: str) -> None:
    if len(report.errors) < MAX_ERRORS:
        report.errors.append(message)


def _parse_timestamp(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _note_timestamp(report: SessionFileReport, record: dict) -> None:
    parsed = _parse_timestamp(record.get("timestamp"))
    if parsed is None:
        return
    text = record["timestamp"]
    if report.first_ts is None or parsed < _parse_timestamp(report.first_ts):
        report.first_ts = text
    if report.last_ts is None or parsed > _parse_timestamp(report.last_ts):
        report.last_ts = text


def _read_records(path: Path, report: SessionFileReport) -> list[dict]:
    records: list[dict] = []
    try:
        handle = path.open("rb")
    except OSError as exc:
        _add_error(report, f"{path}: unreadable: {exc}")
        return records
    with handle:
        while True:
            try:
                chunk = handle.readline(MAX_LINE_BYTES + 1)
            except OSError as exc:
                _add_error(report, f"{path}: read error: {exc}")
                break
            if not chunk:
                break
            terminated = chunk.endswith(b"\n")
            content_length = len(chunk) - 1 if terminated else len(chunk)
            if content_length > MAX_LINE_BYTES:
                report.oversize += 1
                while chunk and not chunk.endswith(b"\n"):
                    try:
                        chunk = handle.readline(MAX_LINE_BYTES + 1)
                    except OSError:
                        chunk = b""
                continue
            raw = chunk[:-1] if terminated else chunk
            if not raw.strip():
                continue
            text = raw.decode("utf-8", "replace")
            try:
                record = json.loads(text)
            except json.JSONDecodeError as exc:
                if not terminated:
                    report.truncated_tail += 1
                else:
                    report.malformed += 1
                    _add_error(report, f"{path}: malformed line: {exc}")
                continue
            if not isinstance(record, dict):
                report.malformed += 1
                _add_error(report, f"{path}: non-object JSON record")
                continue
            records.append(record)
    return records


def _apply_messages(
    report: SessionFileReport,
    messages: list[dict],
    auxiliary: list[dict],
) -> None:
    for record in messages:
        message = record.get("message")
        if not isinstance(message, dict):
            report.malformed += 1
            _add_error(report, "message record without an object message")
            continue
        role = message.get("role")
        if role == "assistant":
            report.assistant_messages += 1
            usage = _parse_usage(message.get("usage"))
            if usage is None:
                report.requests_without_usage += 1
                continue
            report.tokens += usage.total_tokens
            report.component_tokens += usage.components
            if usage.cost_total is None:
                report.cost_missing += 1
            else:
                report.cost_usd = (report.cost_usd or 0.0) + usage.cost_total
            snapshot = message.get("contextSnapshot")
            if isinstance(snapshot, dict) and _nonneg_int(snapshot.get("promptTokens")):
                report.context_snapshots += 1
                prompt = snapshot["promptTokens"]
                report.context_tokens += prompt + usage.output
                report.covered_request_tokens += usage.total_tokens
                if prompt != usage.input + usage.cache_read + usage.cache_write:
                    report.context_mismatches += 1
        elif role == "user":
            report.turns += 1

    for record in auxiliary:
        report.auxiliary_requests += 1
        usage = _parse_usage(record.get("usage"))
        if usage is None:
            report.auxiliary_without_usage += 1
            continue
        report.auxiliary_tokens += usage.total_tokens
        report.auxiliary_component_tokens += usage.components
        if usage.cost_total is None:
            report.cost_missing += 1
        else:
            report.auxiliary_cost_usd = (
                report.auxiliary_cost_usd or 0.0
            ) + usage.cost_total


def _opencode_message(record: dict) -> dict | None:
    """Turn one opencode ``step_finish`` event into an assistant message record.

    opencode (``run --format json``) writes one JSON event per line; the
    ``step_finish`` part carries that request's tokens and cost.  Reasoning
    tokens are counted as output-side tokens in the total.
    """
    part = record.get("part")
    if not isinstance(part, dict):
        return None
    tokens = part.get("tokens")
    usage = None
    if isinstance(tokens, dict):
        cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
        counts = {
            "input": tokens.get("input"),
            "output": tokens.get("output"),
            "reasoning": tokens.get("reasoning", 0),
            "cacheRead": cache.get("read"),
            "cacheWrite": cache.get("write"),
        }
        if all(_nonneg_int(value) for value in counts.values()):
            total = sum(counts.values())
            usage = {
                "input": counts["input"],
                "output": counts["output"] + counts["reasoning"],
                "cacheRead": counts["cacheRead"],
                "cacheWrite": counts["cacheWrite"],
                "totalTokens": total,
            }
            if _nonneg_number(part.get("cost")):
                usage["cost"] = {"total": part["cost"]}
    message = {"role": "assistant"}
    if usage is not None:
        message["usage"] = usage
    return {"type": "message", "id": part.get("id"), "message": message}


def _opencode_timestamp(record: dict) -> None:
    """Give an opencode event (epoch milliseconds) an ISO timestamp in place."""
    stamp = record.get("timestamp")
    if isinstance(stamp, (int, float)) and not isinstance(stamp, bool) and stamp > 0:
        record["timestamp"] = (
            datetime.fromtimestamp(stamp / 1000, tz=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
        )


def _parse_file(
    path: Path,
    root: Path,
    seen: set[tuple[str, str]],
) -> tuple[SessionFileReport, list[dict], list[dict]]:
    report = SessionFileReport(path=Path(path).relative_to(root).as_posix())
    records = _read_records(path, report)

    session_id = None
    parent_session = None
    for record in records:
        if record.get("type") == "session":
            if isinstance(record.get("id"), str):
                session_id = record["id"]
            if isinstance(record.get("parentSession"), str):
                parent_session = record["parentSession"]
            break
    report.session_id = session_id
    report.parent_session = parent_session
    key_prefix = session_id or report.path

    messages: list[dict] = []
    auxiliary: list[dict] = []
    for record in records:
        _opencode_timestamp(record)
        _note_timestamp(report, record)
        kind = record.get("type")
        if kind == "step_finish" or kind == "step-finish":
            sid = record.get("sessionID")
            if session_id is None and isinstance(sid, str):
                session_id = report.session_id = sid
                key_prefix = sid
            converted = _opencode_message(record)
            if converted is None:
                report.malformed += 1
                continue
            record_id = converted.get("id")
            if isinstance(record_id, str):
                key = (key_prefix, record_id)
                if key in seen:
                    report.duplicates += 1
                    continue
                seen.add(key)
            messages.append(converted)
        elif kind == "tool_use":
            report.tool_calls += 1
        elif kind == "message":
            record_id = record.get("id")
            if isinstance(record_id, str):
                key = (key_prefix, record_id)
                if key in seen:
                    report.duplicates += 1
                    continue
                seen.add(key)
            messages.append(record)
        elif kind == "model_usage":
            auxiliary.append(record)
        elif kind == "custom" and record.get("customType") == "tool_execution_start":
            report.tool_calls += 1

    _apply_messages(report, messages, auxiliary)
    return report, messages, auxiliary


def parse_session_file(path: Path, root: Path | None = None) -> SessionFileReport:
    """Parse one session file without cross-file deduplication."""
    path = Path(path)
    root = Path(root) if root is not None else path.parent
    if not path.is_relative_to(root):
        root = path.parent
    report, _messages, _auxiliary = _parse_file(path, root, set())
    return report


def _merge_totals(accounting: Accounting, report: SessionFileReport) -> None:
    accounting.request_tokens += report.tokens
    accounting.component_tokens += report.component_tokens
    accounting.context_tokens += report.context_tokens
    accounting.covered_request_tokens += report.covered_request_tokens
    accounting.context_mismatches += report.context_mismatches
    accounting.context_snapshots += report.context_snapshots
    accounting.auxiliary_tokens += report.auxiliary_tokens
    accounting.auxiliary_component_tokens += report.auxiliary_component_tokens
    if report.auxiliary_cost_usd is not None:
        accounting.auxiliary_cost_usd = (
            accounting.auxiliary_cost_usd or 0.0
        ) + report.auxiliary_cost_usd
        accounting.cost_usd = (
            accounting.cost_usd or 0.0
        ) + report.auxiliary_cost_usd
    if report.cost_usd is not None:
        accounting.cost_usd = (accounting.cost_usd or 0.0) + report.cost_usd
    accounting.cost_missing += report.cost_missing
    accounting.requests += report.assistant_messages
    accounting.auxiliary_requests += report.auxiliary_requests
    accounting.tools += report.tool_calls
    accounting.turns += report.turns
    accounting.requests_without_usage += report.requests_without_usage
    accounting.auxiliary_without_usage += report.auxiliary_without_usage
    accounting.malformed += report.malformed
    accounting.oversize += report.oversize
    accounting.truncated_tail += report.truncated_tail
    accounting.duplicates += report.duplicates
    for message in report.errors:
        if len(accounting.errors) < MAX_ERRORS:
            accounting.errors.append(message)
    first = _parse_timestamp(report.first_ts)
    last = _parse_timestamp(report.last_ts)
    if first is not None and (
        accounting.first_record_ts is None
        or first < _parse_timestamp(accounting.first_record_ts)
    ):
        accounting.first_record_ts = report.first_ts
    if last is not None and (
        accounting.last_record_ts is None
        or last > _parse_timestamp(accounting.last_record_ts)
    ):
        accounting.last_record_ts = report.last_ts


def account(session_dir: Path) -> Accounting:
    """Account every ``*.jsonl`` file below ``session_dir``.

    A missing directory is an empty accounting with ``reconciled`` null.  A
    symlinked or non-regular entry is counted and skipped; content problems
    are recorded rather than raised.
    """
    accounting = Accounting()
    directory = Path(session_dir)
    if not directory.exists() or not directory.is_dir():
        return accounting

    paths = sorted(
        (path for path in directory.rglob("*.jsonl")),
        key=lambda path: path.relative_to(directory).as_posix(),
    )
    seen: set[tuple[str, str]] = set()
    for path in paths:
        if path.is_symlink() or not path.is_file():
            accounting.symlink_skipped += 1
            continue
        report, _messages, _auxiliary = _parse_file(path, directory, seen)
        accounting.files.append(report)
        _merge_totals(accounting, report)
    return accounting
