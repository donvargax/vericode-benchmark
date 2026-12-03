"""Immutable trace events and the canonical JSON Lines codec.

A Tessera trace is one JSON object per line.  Every event has the same
leading keys in this exact order -- ``seq``, ``epoch``, ``action`` --
followed by that action's fields in their canonical order:

=================  ==================================  ============================
action             fields (canonical order)            value types
=================  ==================================  ============================
``begin``          ``txn``, ``ts``                     str, int
``read``           ``txn``, ``cell``, ``key``          str, str, str
``read_ok``        ``txn``, ``cell``, ``key``, ``value``  str, str, str, str
``write``          ``txn``, ``cell``, ``key``          str, str, str
``prepare``        ``txn``, ``cell``, ``pts``          str, str, int
``vote``           ``txn``, ``cell``, ``yes``          str, str, bool
``decide``         ``txn``, ``decision``, ``cts``      str, str, int
``apply``          ``txn``, ``cell``                   str, str
``abort``          ``txn``, ``cell``                   str, str
``acquire``        ``owner``, ``ok``                   str, bool
``release``        ``owner``                          str
``park``           ``txn``, ``reason``                str, str
``wake``           ``txn``                            str
``recover``        (none)                              --
``crash``          (none)                              --
=================  ==================================  ============================

``decision`` is one of ``"commit"`` and ``"abort"``.  ``read_ok`` is the
successful-read result event: a successful read step emits ``read_ok``,
an unsuccessful one emits ``read``.

The canonical line is ``json.dumps(event.as_dict(), separators=(",", ":"),
ensure_ascii=False)`` with no trailing newline; ``TraceWriter`` appends
exactly one newline per event.  ``seq`` starts at 1 and is contiguous with
no gaps.  ``decode`` accepts any key order and canonicalises it, but
rejects unknown, extra or missing fields, a non-object line, wrong types,
and trailing content; ``read_trace`` additionally rejects a first ``seq``
other than 1 and any non-contiguous sequence.

``Event`` is frozen and compared structurally; events are never mutated.
``DECISION_ACTIONS`` names the actions whose top-level ``epoch`` is the
deciding instance's harness stamp.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

TRACE_ACTIONS = (
    "begin",
    "read",
    "read_ok",
    "write",
    "prepare",
    "vote",
    "decide",
    "apply",
    "abort",
    "acquire",
    "release",
    "park",
    "wake",
    "recover",
    "crash",
)

ACTION_FIELDS: dict[str, tuple[str, ...]] = {
    "begin": ("txn", "ts"),
    "read": ("txn", "cell", "key"),
    "read_ok": ("txn", "cell", "key", "value"),
    "write": ("txn", "cell", "key"),
    "prepare": ("txn", "cell", "pts"),
    "vote": ("txn", "cell", "yes"),
    "decide": ("txn", "decision", "cts"),
    "apply": ("txn", "cell"),
    "abort": ("txn", "cell"),
    "acquire": ("owner", "ok"),
    "release": ("owner",),
    "park": ("txn", "reason"),
    "wake": ("txn",),
    "recover": (),
    "crash": (),
}

#: Actions whose top-level ``epoch`` is the deciding instance's harness stamp.
DECISION_ACTIONS = frozenset({"decide"})

_STR_FIELDS = frozenset(
    {"txn", "cell", "key", "owner", "reason", "decision", "value"}
)
_INT_FIELDS = frozenset({"ts", "pts", "cts"})
_BOOL_FIELDS = frozenset({"yes", "ok"})


class TraceError(ValueError):
    """A trace event or trace line is not canonical."""


def _check_field(name: str, value: object) -> None:
    if name in _STR_FIELDS:
        if not isinstance(value, str):
            raise TraceError(f"field {name!r} must be a string, got {type(value).__name__}")
    elif name in _INT_FIELDS:
        if type(value) is not int:
            raise TraceError(f"field {name!r} must be an int, got {type(value).__name__}")
    elif name in _BOOL_FIELDS:
        if type(value) is not bool:
            raise TraceError(f"field {name!r} must be a bool, got {type(value).__name__}")
    else:
        raise TraceError(f"unknown field {name!r}")
    if name == "decision" and value not in ("commit", "abort"):
        raise TraceError(f"decision must be 'commit' or 'abort', got {value!r}")


@dataclass(frozen=True, slots=True)
class Event:
    """One immutable trace event.

    ``fields`` holds ``(name, value)`` pairs exactly matching
    ``ACTION_FIELDS[action]`` in order; instances are validated in
    ``__post_init__`` and rejected with ``TraceError``.
    """

    seq: int
    epoch: int
    action: str
    fields: tuple[tuple[str, object], ...] = ()

    def __post_init__(self) -> None:
        if type(self.seq) is not int or self.seq < 1:
            raise TraceError(f"seq must be an int >= 1, got {self.seq!r}")
        if type(self.epoch) is not int or self.epoch < 0:
            raise TraceError(f"epoch must be an int >= 0, got {self.epoch!r}")
        if not isinstance(self.action, str) or self.action not in ACTION_FIELDS:
            raise TraceError(f"unknown action {self.action!r}")
        expected = ACTION_FIELDS[self.action]
        if not isinstance(self.fields, tuple):
            raise TraceError("fields must be a tuple of (name, value) pairs")
        if len(self.fields) != len(expected):
            raise TraceError(
                f"{self.action} takes fields {expected}, got {len(self.fields)}"
            )
        for item, expected_name in zip(self.fields, expected):
            if not isinstance(item, tuple) or len(item) != 2:
                raise TraceError("fields must be a tuple of (name, value) pairs")
            name, value = item
            if name != expected_name:
                raise TraceError(
                    f"{self.action} field order is {expected}, got "
                    f"{tuple(n for n, _ in self.fields)}"
                )
            _check_field(name, value)

    def as_dict(self) -> dict[str, object]:
        """A new dict in canonical order (``seq``, ``epoch``, ``action``, fields)."""
        out: dict[str, object] = {
            "seq": self.seq,
            "epoch": self.epoch,
            "action": self.action,
        }
        for name, value in self.fields:
            out[name] = value
        return out

    def to_json(self) -> str:
        """The canonical JSON line for this event, with no trailing newline."""
        return encode(self)


def encode(event: Event) -> str:
    """Encode one event as its canonical JSON line, without a newline."""
    if not isinstance(event, Event):
        raise TraceError(f"can only encode an Event, got {type(event).__name__}")
    return json.dumps(event.as_dict(), separators=(",", ":"), ensure_ascii=False)


def decode(line: str) -> Event:
    """Decode one canonical line into an ``Event``.

    Exactly one trailing ``"\\n"`` is accepted; any other newline or
    carriage return in the text is rejected as trailing content.  JSON key
    order is not significant -- the result carries the canonical field
    order -- but the field set and types must be exact.
    """
    if not isinstance(line, str):
        raise TraceError(f"a trace line must be a string, got {type(line).__name__}")
    text = line[:-1] if line.endswith("\n") else line
    if "\n" in text or "\r" in text:
        raise TraceError("a trace line may carry exactly one trailing newline")
    try:
        obj, end = json.JSONDecoder().raw_decode(text)
    except (ValueError, TypeError) as exc:
        raise TraceError(f"not a JSON value: {exc}") from exc
    if end != len(text):
        raise TraceError("trailing content after the JSON value")
    if not isinstance(obj, dict):
        raise TraceError("a trace event must be a JSON object")
    action = obj.get("action")
    if not isinstance(action, str) or action not in ACTION_FIELDS:
        raise TraceError(f"unknown action {action!r}")
    allowed = {"seq", "epoch", "action"} | set(ACTION_FIELDS[action])
    present = set(obj)
    extra = present - allowed
    if extra:
        raise TraceError(f"unexpected fields {sorted(extra)} for {action}")
    missing = allowed - present
    if missing:
        raise TraceError(f"missing fields {sorted(missing)} for {action}")
    fields = tuple((name, obj[name]) for name in ACTION_FIELDS[action])
    return Event(seq=obj["seq"], epoch=obj["epoch"], action=action, fields=fields)


def read_trace(path: str | os.PathLike[str]) -> list[Event]:
    """Read a trace file, requiring ``seq`` to start at 1 and be contiguous."""
    with open(path, "r", encoding="utf-8", newline="") as handle:
        text = handle.read()
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    events: list[Event] = []
    for index, line in enumerate(lines, start=1):
        event = decode(line)
        if event.seq != index:
            raise TraceError(
                f"non-contiguous seq: expected {index}, got {event.seq}"
            )
        events.append(event)
    return events


class TraceWriter:
    """Write one canonical JSON line per event to a path.

    The file is truncated on open.  ``write`` appends ``encode(event)``
    followed by exactly one newline; it never mutates the event.
    """

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._handle = open(path, "w", encoding="utf-8", newline="")

    def write(self, event: Event) -> None:
        self._handle.write(encode(event))
        self._handle.write("\n")

    def close(self) -> None:
        self._handle.close()

    def __enter__(self) -> "TraceWriter":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
