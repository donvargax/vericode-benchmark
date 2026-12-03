"""The gate's hand-authored legal and near-miss corpus.

``load_corpus`` reads ``gate/corpus/manifest.json``, validates its closed
shape, decodes every canonical JSONL trace and checks each entry's declared
trigger patterns against its own trace.  ``check_corpus`` (in
``gate.check``) then runs the monitors over the loaded state.

The manifest is a declarative asset: it is not produced by the reference or
by the fixtures, and it is never rewritten by a gate run.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from harness.trace import ACTION_FIELDS, TRACE_ACTIONS, Event, read_trace

__all__ = [
    "Corpus",
    "CorpusEntry",
    "load_corpus",
    "trigger_patterns_match",
    "trigger_positions",
    "trigger_present",
]

CORPUS_VERSION = 1
KINDS = ("legal", "near-miss")
PROPERTIES = ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8")
STATUSES = ("COMPLETED", "BUDGET_EXHAUSTED", "DEADLOCK", "STALL")

_REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
_MANIFEST = PurePosixPath("gate/corpus/manifest.json")


@dataclass(frozen=True, slots=True)
class CorpusEntry:
    """One validated corpus trace and its declared durable state."""

    id: str
    path: str
    kind: str
    property: str
    status: str
    cells: tuple[str, ...]
    keys: tuple[str, ...]
    trigger: tuple[Mapping[str, object], ...]
    trigger_order: tuple[tuple[int, int], ...]
    intended_code: str | None
    acknowledged: tuple[Mapping[str, str], ...]
    state: Mapping[str, Any]
    events: tuple[Event, ...]


@dataclass(frozen=True, slots=True)
class Corpus:
    """Every validated corpus entry, in manifest order."""

    entries: tuple[CorpusEntry, ...]
    manifest_path: Path

    def entry(self, entry_id: str) -> CorpusEntry:
        for entry in self.entries:
            if entry.id == entry_id:
                return entry
        raise KeyError(entry_id)

    def by_kind(self, kind: str) -> tuple[CorpusEntry, ...]:
        return tuple(entry for entry in self.entries if entry.kind == kind)


def _fail(message: str) -> None:
    raise ValueError(f"corpus manifest: {message}")


def load_corpus(root: str | Path | None = None) -> Corpus:
    """Load and validate the corpus rooted at ``root`` (default: repository)."""
    root_path = Path(root) if root is not None else _REPOSITORY_ROOT
    manifest_path = root_path / _MANIFEST
    if not manifest_path.is_file():
        raise ValueError(f"corpus manifest not found at {manifest_path}")
    with manifest_path.open("r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    if not isinstance(manifest, dict):
        _fail("the top level must be an object")
    if (
        type(manifest.get("version")) is not int
        or manifest.get("version") != CORPUS_VERSION
    ):
        _fail(f"version must be {CORPUS_VERSION}, got {manifest.get('version')!r}")
    raw_entries = manifest.get("entries")
    if not isinstance(raw_entries, list):
        _fail("entries must be a list")
    if len(raw_entries) != 16:
        _fail(f"exactly 16 entries are required, got {len(raw_entries)}")

    entries: list[CorpusEntry] = []
    seen_ids: set[str] = set()
    for position, raw in enumerate(raw_entries):
        entry = _load_entry(root_path, raw, position)
        if entry.id in seen_ids:
            _fail(f"duplicate entry id {entry.id!r}")
        seen_ids.add(entry.id)
        entries.append(entry)

    for property_id in PROPERTIES:
        for kind in KINDS:
            found = [
                entry
                for entry in entries
                if entry.property == property_id and entry.kind == kind
            ]
            if len(found) != 1:
                _fail(
                    f"expected exactly one {kind} entry for {property_id}, "
                    f"found {len(found)}"
                )
    return Corpus(tuple(entries), manifest_path)


def _load_entry(root: Path, raw: object, position: int) -> CorpusEntry:
    where = f"entry {position}"
    if not isinstance(raw, dict):
        _fail(f"{where} must be an object")
    entry_id = raw.get("id")
    if not isinstance(entry_id, str) or not entry_id:
        _fail(f"{where} has no string id")
    where = f"entry {entry_id!r}"
    kind = raw.get("kind")
    if kind not in KINDS:
        _fail(f"{where} kind must be one of {KINDS}, got {kind!r}")
    property_id = raw.get("property")
    if property_id not in PROPERTIES:
        _fail(f"{where} property must be one of {PROPERTIES}, got {property_id!r}")
    status = raw.get("status")
    if status not in STATUSES:
        _fail(f"{where} status must be one of {STATUSES}, got {status!r}")
    path = raw.get("path")
    if not isinstance(path, str):
        _fail(f"{where} has no string path")
    expected_path = f"gate/corpus/{kind}/{entry_id}.jsonl"
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts or pure.parts[:2] != ("gate", "corpus"):
        _fail(f"{where} path {path!r} escapes gate/corpus/")
    if path != expected_path:
        _fail(
            f"{where} path {path!r} does not match its id and kind "
            f"({expected_path!r})"
        )
    trace_path = root / path
    if not trace_path.is_file():
        _fail(f"{where} trace file {trace_path} does not exist")
    try:
        events = tuple(read_trace(trace_path))
    except Exception as exc:  # a non-canonical trace is a manifest defect
        _fail(f"{where} trace is not canonical: {exc}")

    cells = _string_list(raw.get("cells"), f"{where} cells")
    keys = _string_list(raw.get("keys"), f"{where} keys")
    trigger = _trigger_patterns(raw.get("trigger"), f"{where} trigger")
    trigger_order = _trigger_order(raw.get("trigger_order"), len(trigger), where)
    if not trigger_present(events, trigger, trigger_order):
        _fail(f"{where} declared trigger patterns are absent from its trace")

    intended_code = raw.get("intended_code")
    if kind == "legal":
        if intended_code is not None:
            _fail(f"{where} legal entry must not declare intended_code")
    else:
        if not isinstance(intended_code, str) or not intended_code:
            _fail(f"{where} near-miss entry must declare a non-empty intended_code")

    acknowledged = _acknowledged(raw.get("acknowledged"), where)
    state = _validate_state(raw.get("state"), where)
    return CorpusEntry(
        id=entry_id,
        path=path,
        kind=kind,
        property=property_id,
        status=status,
        cells=cells,
        keys=keys,
        trigger=trigger,
        trigger_order=trigger_order,
        intended_code=intended_code,
        acknowledged=acknowledged,
        state=state,
        events=events,
    )


def _string_list(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"corpus manifest: {where} must be a non-empty list")
    if any(not isinstance(item, str) or not item for item in value):
        raise ValueError(f"corpus manifest: {where} must hold non-empty strings")
    return tuple(value)


def _trigger_patterns(value: object, where: str) -> tuple[Mapping[str, object], ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"corpus manifest: {where} must be a non-empty list")
    patterns: list[Mapping[str, object]] = []
    for pattern in value:
        if not isinstance(pattern, dict):
            raise ValueError(f"corpus manifest: {where} patterns must be objects")
        action = pattern.get("action")
        if action not in TRACE_ACTIONS:
            raise ValueError(
                f"corpus manifest: {where} pattern action {action!r} is not a "
                "trace action"
            )
        allowed = {"action", *ACTION_FIELDS[action]}
        unknown = set(pattern) - allowed
        if unknown:
            raise ValueError(
                f"corpus manifest: {where} pattern for {action} names unknown "
                f"fields {sorted(unknown)}"
            )
        patterns.append(dict(pattern))
    return tuple(patterns)


def _trigger_order(
    value: object, pattern_count: int, where: str
) -> tuple[tuple[int, int], ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(f"corpus manifest: {where} trigger_order must be a list")
    pairs: list[tuple[int, int]] = []
    for pair in value:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or type(pair[0]) is not int
            or type(pair[1]) is not int
        ):
            raise ValueError(
                f"corpus manifest: {where} trigger_order entries must be "
                "[earlier, later] integer pairs"
            )
        earlier, later = pair
        if not (0 <= earlier < pattern_count and 0 <= later < pattern_count):
            raise ValueError(
                f"corpus manifest: {where} trigger_order index out of range"
            )
        if earlier == later:
            raise ValueError(
                f"corpus manifest: {where} trigger_order pair names one pattern"
            )
        pairs.append((earlier, later))
    return tuple(pairs)


def _acknowledged(value: object, where: str) -> tuple[Mapping[str, str], ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(f"corpus manifest: {where} acknowledged must be a list")
    items: list[Mapping[str, str]] = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"txn", "decision"}:
            raise ValueError(
                f"corpus manifest: {where} acknowledged items must be "
                '{"txn": ..., "decision": ...} objects'
            )
        if not isinstance(item["txn"], str) or item["decision"] not in (
            "commit",
            "abort",
        ):
            raise ValueError(
                f"corpus manifest: {where} acknowledged item has an invalid "
                "txn or decision"
            )
        items.append({"txn": item["txn"], "decision": item["decision"]})
    return tuple(items)


def _validate_state(value: object, where: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"corpus manifest: {where} state must be an object")
    epoch = value.get("epoch", 0)
    if type(epoch) is not int or epoch < 0:
        raise ValueError(f"corpus manifest: {where} state epoch must be an int >= 0")
    for field_name in ("prepared", "decisions", "applied", "versions"):
        if not isinstance(value.get(field_name, []), list):
            raise ValueError(
                f"corpus manifest: {where} state {field_name} must be a list"
            )
    for item in value.get("prepared", []):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("cell"), str)
            or not isinstance(item.get("txn"), str)
            or type(item.get("pts")) is not int
        ):
            raise ValueError(
                f"corpus manifest: {where} prepared entries need cell, txn and pts"
            )
        writeset = item.get("writeset")
        if writeset is not None and not _writeset_ok(writeset):
            raise ValueError(
                f"corpus manifest: {where} prepared writeset must be null or "
                "a list of [key, value] string pairs"
            )
    for item in value.get("decisions", []):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("txn"), str)
            or item.get("decision") not in ("commit", "abort")
            or type(item.get("commit_ts", -1)) is not int
            or type(item.get("epoch", 0)) is not int
        ):
            raise ValueError(
                f"corpus manifest: {where} decision entries need txn, decision, "
                "commit_ts and epoch"
            )
    for item in value.get("applied", []):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("txn"), str)
            or not isinstance(item.get("cell"), str)
            or type(item.get("commit_ts")) is not int
        ):
            raise ValueError(
                f"corpus manifest: {where} applied entries need txn, cell and "
                "commit_ts"
            )
    for item in value.get("versions", []):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("cell"), str)
            or not isinstance(item.get("key"), str)
            or type(item.get("commit_ts")) is not int
            or not isinstance(item.get("value"), str)
        ):
            raise ValueError(
                f"corpus manifest: {where} version entries need cell, key, "
                "commit_ts and value"
            )
    return dict(value)


def _writeset_ok(value: object) -> bool:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        return False
    for pair in value:
        if (
            not isinstance(pair, Sequence)
            or isinstance(pair, (str, bytes))
            or len(pair) != 2
            or not isinstance(pair[0], str)
            or not isinstance(pair[1], str)
        ):
            return False
    return True


# ----------------------------------------------------------------------
# Trigger evaluation
# ----------------------------------------------------------------------


def _pattern_matches(event: Event, pattern: Mapping[str, object]) -> bool:
    if event.action != pattern["action"]:
        return False
    actual = dict(event.fields)
    return all(
        actual.get(name) == value
        for name, value in pattern.items()
        if name != "action"
    )


def trigger_positions(
    events: Sequence[Event], trigger: Sequence[Mapping[str, object]]
) -> tuple[tuple[int, ...], ...]:
    """For each trigger pattern, the indices of every matching event."""
    return tuple(
        tuple(
            index
            for index, event in enumerate(events)
            if _pattern_matches(event, pattern)
        )
        for pattern in trigger
    )


def trigger_patterns_match(
    events: Sequence[Event], trigger: Sequence[Mapping[str, object]]
) -> bool:
    """Whether every trigger pattern matches at least one event."""
    return all(trigger_positions(events, trigger))


def trigger_present(
    events: Sequence[Event],
    trigger: Sequence[Mapping[str, object]],
    trigger_order: Sequence[tuple[int, int]] = (),
) -> bool:
    """Whether every pattern matches and each declared order pair holds."""
    positions = trigger_positions(events, trigger)
    if any(not matched for matched in positions):
        return False
    for earlier, later in trigger_order:
        if not any(
            first < second
            for first in positions[earlier]
            for second in positions[later]
        ):
            return False
    return True
