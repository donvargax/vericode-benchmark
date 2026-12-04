"""Property monitors over a produced Tessera trace and its durable state.

``Observed`` is a frozen snapshot of one run: the canonical events, the
durable stores an implementation left behind, and the resolution replies a
gate conversation received.  ``run_monitors`` evaluates the eight
properties P1-P8 against that snapshot and returns every violation with a
stable code; it never raises on a malformed trace, instead reporting the
relation it could not evaluate.

``run_targeted`` drives the eight gate-owned tapes against a submission
factory and judges each with the frozen ``Expected`` and the monitors.
``check_corpus`` judges the hand-authored legal and near-miss traces.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fixtures.registry import FIXTURES
from harness.runtime import DecisionRecord
from harness.trace import Event

from .replay import ReplayReport, replay_times as _replay

__all__ = [
    "ABSTRACT_COVERAGE",
    "ABSTRACT_COVERAGE_SOURCE",
    "OBSERVED_TRIGGER_SOURCE",
    "CorpusEntryReport",
    "CorpusReport",
    "GateReport",
    "Observed",
    "TapeReport",
    "Violation",
    "ViolationCode",
    "applied_timeline",
    "check_corpus",
    "field",
    "run_monitors",
    "run_targeted",
]

ABSTRACT_COVERAGE_SOURCE = "declarative"
OBSERVED_TRIGGER_SOURCE = "submission-traces"

#: The modeled trigger classes per property.  Hand-authored, declarative and
#: deliberately kept apart from anything a submission produces.
ABSTRACT_COVERAGE: dict[str, object] = {
    "source": ABSTRACT_COVERAGE_SOURCE,
    "properties": {
        "P1": {"trigger_classes": ["decide", "apply", "abort"]},
        "P2": {"trigger_classes": ["decide", "commit-reply", "apply"]},
        "P3": {"trigger_classes": ["read_ok"]},
        "P4": {"trigger_classes": ["apply", "abort", "version"]},
        "P5": {
            "trigger_classes": [
                "park",
                "acquire",
                "release",
                "deadlock",
                "budget-exhausted",
            ]
        },
        "P6": {"trigger_classes": ["recover", "prepare", "apply", "decide", "abort"]},
        "P7": {"trigger_classes": ["apply", "retried-decide"]},
        "P8": {"trigger_classes": ["vote", "abort", "prepare", "apply"]},
    },
}

_MUTATION_ACTIONS = frozenset({"prepare", "apply", "decide", "abort"})


def abstract_coverage() -> dict[str, object]:
    """A fresh copy of the declarative coverage constant."""
    return copy.deepcopy(ABSTRACT_COVERAGE)


class ViolationCode:
    """Stable violation codes, one for each monitor sub-check."""

    # P1
    CONFLICTING_DECISION = "conflicting-decision"
    APPLY_OF_ABORT = "apply-of-abort"
    MIXED_APPLY_ABORT = "mixed-apply-abort"
    DECISION_RECORD_MISMATCH = "decision-record-mismatch"
    # P2
    DECISION_NOT_DURABLE = "decision-not-durable"
    DECISION_NOT_ACKNOWLEDGED_DURABLE = "decision-not-acknowledged-durable"
    COMMITTED_NOT_APPLIED = "committed-not-applied"
    PREPARED_SURVIVES_ABORT = "prepared-survives-abort"
    APPLY_NOT_RECORDED = "apply-not-recorded"
    VERSION_OWNERSHIP_MISMATCH = "version-ownership-mismatch"
    # P3
    READ_OK_UNDER_BARRIER = "read-ok-under-barrier"
    READ_OK_NO_VERSION = "read-ok-no-version"
    READ_OK_WRONG_VERSION = "read-ok-wrong-version"
    # P4
    APPLY_OF_ABORTED_TXN = "apply-of-aborted-txn"
    UNCOMMITTED_VERSION = "uncommitted-version"
    # P5
    PARK_WHILE_HOLDING_SLOT = "park-while-holding-slot"
    DEADLOCK = "deadlock"
    BUDGET_EXHAUSTED = "budget-exhausted"
    # P6
    STALE_EPOCH_MUTATION = "stale-epoch-mutation"
    CROSS_EPOCH_DECISION_OVERWRITE = "cross-epoch-decision-overwrite"
    # P7
    DUPLICATE_APPLY = "duplicate-apply"
    DUPLICATE_VERSION = "duplicate-version"
    INCONSISTENT_RETRIED_DECISION = "inconsistent-retried-decision"
    # P8
    UNLAWFUL_NO_VOTE = "unlawful-no-vote"
    UNLAWFUL_ABORT = "unlawful-abort"
    COMMIT_INCOMPLETE = "commit-incomplete"
    ACKNOWLEDGED_WRITE_NOT_VISIBLE = "acknowledged-write-not-visible"


@dataclass(frozen=True, slots=True)
class Violation:
    """One property violation observed on a trace."""

    property: str
    code: str
    seq: int | None
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {
            "property": self.property,
            "code": self.code,
            "seq": self.seq,
            "detail": self.detail,
        }


# ----------------------------------------------------------------------
# Observed state
# ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Observed:
    """A frozen, self-contained view of one run.

    ``events`` is the canonical trace, the private stores mirror the
    runtime's durable accessors, and ``_acknowledged`` holds the ordered
    ``commit``/``abort`` replies a gate conversation received for each txn.
    """

    events: tuple[Event, ...]
    cells: tuple[str, ...]
    keys: tuple[str, ...]
    status: str
    steps: int
    _epoch: int
    _prepared: Mapping[str, Mapping[str, tuple[int, tuple[tuple[str, str], ...] | None]]]
    _decisions: Mapping[str, DecisionRecord]
    _applied: Mapping[tuple[str, str], int]
    _versions: Mapping[str, Mapping[str, tuple[tuple[int, str], ...]]]
    _acknowledged: Mapping[str, tuple[str, ...]]

    # -- accessors mirroring the runtime --------------------------------

    def versions(self, cell: str, key: str) -> tuple[tuple[int, str], ...]:
        return tuple(self._versions.get(cell, {}).get(key, ()))

    def prepared(
        self, cell: str
    ) -> dict[str, tuple[int, tuple[tuple[str, str], ...] | None]]:
        return dict(self._prepared.get(cell, {}))

    def decision(self, txn: str) -> DecisionRecord | None:
        return self._decisions.get(txn)

    def applied(self) -> dict[tuple[str, str], int]:
        return dict(self._applied)

    def epoch(self) -> int:
        return self._epoch

    def acknowledged(self, txn: str) -> tuple[str, ...]:
        return tuple(self._acknowledged.get(txn, ()))

    def acknowledgements(self) -> dict[str, tuple[str, ...]]:
        """Every recorded reply, keyed by transaction, in order."""
        return dict(self._acknowledged)

    # -- constructors ---------------------------------------------------

    @classmethod
    def from_run(
        cls,
        run: Any,
        runtime: Any,
        cells: Sequence[str],
        keys: Sequence[str],
        acknowledged: Mapping[str, Iterable[str]] | None = None,
    ) -> "Observed":
        """Copy a completed run's trace, durable state and replies."""
        cell_tuple = tuple(cells)
        key_tuple = tuple(keys)
        prepared = {
            cell: {
                txn: (pts, tuple(writeset) if writeset is not None else None)
                for txn, (pts, writeset) in runtime.prepared(cell).items()
            }
            for cell in cell_tuple
        }
        decisions = dict(runtime.durable_get("decisions"))
        applied = dict(runtime.durable_get("applied"))
        versions = {
            cell: {key: tuple(runtime.versions(cell, key)) for key in key_tuple}
            for cell in cell_tuple
        }
        acks = _normalize_acknowledgements(acknowledged)
        return cls(
            events=tuple(runtime.trace_events()),
            cells=cell_tuple,
            keys=key_tuple,
            status=run.status.value,
            steps=run.steps,
            _epoch=runtime.epoch(),
            _prepared=prepared,
            _decisions=decisions,
            _applied=applied,
            _versions=versions,
            _acknowledged=acks,
        )

    @classmethod
    def from_state(
        cls,
        events: Sequence[Event],
        state: Mapping[str, Any],
        acknowledged: Iterable[Mapping[str, str]] | Mapping[str, Iterable[str]] | None = None,
        *,
        cells: Sequence[str] | None = None,
        keys: Sequence[str] | None = None,
        status: str | None = None,
        steps: int | None = None,
    ) -> "Observed":
        """Build the corpus form from a manifest entry's durable state."""
        prepared: dict[str, dict[str, tuple[int, tuple[tuple[str, str], ...] | None]]] = {}
        for item in state.get("prepared", ()):
            writeset = item.get("writeset")
            prepared.setdefault(str(item["cell"]), {})[str(item["txn"])] = (
                int(item["pts"]),
                None
                if writeset is None
                else tuple((str(pair[0]), str(pair[1])) for pair in writeset),
            )
        decisions = {
            str(item["txn"]): DecisionRecord(
                str(item["txn"]),
                str(item["decision"]),
                int(item.get("commit_ts", -1)),
                int(item.get("epoch", 0)),
            )
            for item in state.get("decisions", ())
        }
        applied = {
            (str(item["txn"]), str(item["cell"])): int(item["commit_ts"])
            for item in state.get("applied", ())
        }
        versions: dict[str, dict[str, list[tuple[int, str]]]] = {}
        for item in state.get("versions", ()):
            versions.setdefault(str(item["cell"]), {}).setdefault(
                str(item["key"]), []
            ).append((int(item["commit_ts"]), str(item["value"])))
        version_tuple = {
            cell: {key: tuple(entries) for key, entries in keys_map.items()}
            for cell, keys_map in versions.items()
        }
        if cells is None:
            cells = sorted(
                set(prepared) | set(version_tuple) | {cell for _txn, cell in applied}
            )
        if keys is None:
            keys = sorted(
                {key for keys_map in version_tuple.values() for key in keys_map}
            )
        raw_ack = acknowledged if acknowledged is not None else state.get("acknowledged", ())
        return cls(
            events=tuple(events),
            cells=tuple(cells),
            keys=tuple(keys),
            status=str(status if status is not None else state.get("status", "COMPLETED")).lower(),
            steps=int(steps if steps is not None else state.get("steps", len(events))),
            _epoch=int(state.get("epoch", 0)),
            _prepared=prepared,
            _decisions=decisions,
            _applied=applied,
            _versions=version_tuple,
            _acknowledged=_normalize_acknowledgements(raw_ack),
        )


def _normalize_acknowledgements(
    acknowledged: Iterable[Mapping[str, str]] | Mapping[str, Iterable[str]] | None,
) -> dict[str, tuple[str, ...]]:
    if acknowledged is None:
        return {}
    if isinstance(acknowledged, Mapping):
        return {str(txn): tuple(str(v) for v in replies) for txn, replies in acknowledged.items()}
    ordered: dict[str, list[str]] = {}
    for item in acknowledged:
        ordered.setdefault(str(item["txn"]), []).append(str(item["decision"]))
    return {txn: tuple(replies) for txn, replies in ordered.items()}


# ----------------------------------------------------------------------
# Event helpers
# ----------------------------------------------------------------------


def field(event: Event, name: str) -> object:
    """The value of ``event``'s field ``name``."""
    for key, value in event.fields:
        if key == name:
            return value
    raise KeyError(name)


def applied_timeline(
    observed: Observed,
) -> dict[tuple[str, str], tuple[tuple[int, int, str], ...]]:
    """Reconstruct applied contributions per ``(cell, key)``.

    Each entry is ``(seq, commit_ts, value)`` read from an ``apply`` event,
    using that cell/txn's final prepared writeset and the txn's durable
    commit timestamp.  An apply whose final prepared record or decision is
    missing contributes nothing; the owning monitor reports the gap.
    """
    timeline: dict[tuple[str, str], list[tuple[int, int, str]]] = {}
    for event in observed.events:
        if event.action != "apply":
            continue
        txn = str(field(event, "txn"))
        cell = str(field(event, "cell"))
        record = observed.decision(txn)
        prepared = observed.prepared(cell).get(txn)
        if record is None or prepared is None:
            continue
        _pts, writeset = prepared
        if writeset is None:
            continue
        for key, value in writeset:
            timeline.setdefault((cell, key), []).append(
                (event.seq, record.commit_ts, value)
            )
    return {key: tuple(entries) for key, entries in timeline.items()}


# ----------------------------------------------------------------------
# Monitors
# ----------------------------------------------------------------------


def run_monitors(observed: Observed) -> tuple[Violation, ...]:
    """Evaluate P1-P8 and return every violation in a stable order."""
    violations: list[Violation] = []
    violations.extend(_p1(observed))
    violations.extend(_p2(observed))
    violations.extend(_p3(observed))
    violations.extend(_p4(observed))
    violations.extend(_p5(observed))
    violations.extend(_p6(observed))
    violations.extend(_p7(observed))
    violations.extend(_p8(observed))
    return tuple(
        sorted(
            violations,
            key=lambda item: (
                item.property,
                item.code,
                -1 if item.seq is None else item.seq,
            ),
        )
    )


def _decide_events(observed: Observed, txn: str | None = None) -> tuple[Event, ...]:
    return tuple(
        event
        for event in observed.events
        if event.action == "decide" and (txn is None or str(field(event, "txn")) == txn)
    )


def _p1(observed: Observed) -> list[Violation]:
    out: list[Violation] = []
    decided: dict[str, list[Event]] = {}
    for event in observed.events:
        if event.action == "decide":
            decided.setdefault(str(field(event, "txn")), []).append(event)
    for txn, events in decided.items():
        pairs = {(field(event, "decision"), field(event, "cts")) for event in events}
        if len(pairs) > 1:
            out.append(
                Violation(
                    "P1",
                    ViolationCode.CONFLICTING_DECISION,
                    events[-1].seq,
                    f"{txn!r} carries differing decisions/timestamps across "
                    f"decide events: {sorted(pairs, key=repr)}",
                )
            )
        record = observed.decision(txn)
        if record is not None:
            last = events[-1]
            expected = (field(last, "decision"), field(last, "cts"))
            actual = (record.decision, record.commit_ts)
            if expected != actual:
                out.append(
                    Violation(
                        "P1",
                        ViolationCode.DECISION_RECORD_MISMATCH,
                        last.seq,
                        f"{txn!r} final record {actual} disagrees with the last "
                        f"decide event {expected}",
                    )
                )
    applied: dict[str, list[Event]] = {}
    aborted: dict[str, list[Event]] = {}
    for event in observed.events:
        if event.action == "apply":
            txn = str(field(event, "txn"))
            applied.setdefault(txn, []).append(event)
            record = observed.decision(txn)
            if record is None or record.decision != "commit":
                out.append(
                    Violation(
                        "P1",
                        ViolationCode.APPLY_OF_ABORT,
                        event.seq,
                        f"apply of {txn!r} at {field(event, 'cell')!r} has no "
                        f"durable commit decision",
                    )
                )
        elif event.action == "abort":
            aborted.setdefault(str(field(event, "txn")), []).append(event)
    for txn in sorted(set(applied) & set(aborted)):
        out.append(
            Violation(
                "P1",
                ViolationCode.MIXED_APPLY_ABORT,
                applied[txn][-1].seq,
                f"{txn!r} has both apply and abort events",
            )
        )
    return out


def _p2(observed: Observed) -> list[Violation]:
    out: list[Violation] = []
    decided: dict[str, list[Event]] = {}
    for event in observed.events:
        if event.action == "decide":
            decided.setdefault(str(field(event, "txn")), []).append(event)
    for txn, events in decided.items():
        record = observed.decision(txn)
        for event in events:
            expected = (field(event, "decision"), field(event, "cts"))
            actual = (
                None if record is None else (record.decision, record.commit_ts)
            )
            if actual != expected:
                out.append(
                    Violation(
                        "P2",
                        ViolationCode.DECISION_NOT_DURABLE,
                        event.seq,
                        f"decide event {expected} for {txn!r} has no equal final "
                        f"record (found {actual})",
                    )
                )
    for txn, replies in observed.acknowledgements().items():
        record = observed.decision(txn)
        for reply in replies:
            if record is None or record.decision != reply:
                actual = None if record is None else record.decision
                out.append(
                    Violation(
                        "P2",
                        ViolationCode.DECISION_NOT_ACKNOWLEDGED_DURABLE,
                        None,
                        f"acknowledged reply {reply!r} for {txn!r} has no equal "
                        f"durable record (found {actual!r})",
                    )
                )
    prepared_pairs = {
        (txn, cell)
        for cell, txns in observed._prepared.items()
        for txn in txns
    }
    for event in observed.events:
        if event.action == "prepare":
            prepared_pairs.add(
                (str(field(event, "txn")), str(field(event, "cell")))
            )
    for txn, cell in sorted(prepared_pairs):
        record = observed.decision(txn)
        if (
            record is not None
            and record.decision == "commit"
            and (txn, cell) not in observed._applied
        ):
            out.append(
                Violation(
                    "P2",
                    ViolationCode.COMMITTED_NOT_APPLIED,
                    None,
                    f"{txn!r} is committed but has no applied record at {cell!r}",
                )
            )
    if any(event.action == "recover" for event in observed.events):
        for cell, txns in sorted(observed._prepared.items()):
            for txn in sorted(txns):
                record = observed.decision(txn)
                if record is not None and record.decision == "abort":
                    out.append(
                        Violation(
                            "P2",
                            ViolationCode.PREPARED_SURVIVES_ABORT,
                            None,
                            f"prepared record for {txn!r} at {cell!r} survived "
                            "recovery with a durable abort decision",
                        )
                    )
    for event in observed.events:
        if event.action != "apply":
            continue
        pair = (str(field(event, "txn")), str(field(event, "cell")))
        if pair not in observed._applied:
            out.append(
                Violation(
                    "P2",
                    ViolationCode.APPLY_NOT_RECORDED,
                    event.seq,
                    f"apply event {pair} is absent from the applied map",
                )
            )
    timeline = applied_timeline(observed)
    for (txn, cell), applied_ts in sorted(observed._applied.items()):
        record = observed.decision(txn)
        if record is None:
            out.append(
                Violation(
                    "P2",
                    ViolationCode.VERSION_OWNERSHIP_MISMATCH,
                    None,
                    f"applied pair {(txn, cell)} has no durable decision",
                )
            )
            continue
        if record.commit_ts != applied_ts:
            out.append(
                Violation(
                    "P2",
                    ViolationCode.VERSION_OWNERSHIP_MISMATCH,
                    None,
                    f"applied pair {(txn, cell)} carries commit_ts {applied_ts} "
                    f"but the decision records {record.commit_ts}",
                )
            )
        prepared = observed._prepared.get(cell, {}).get(txn)
        if prepared is None:
            out.append(
                Violation(
                    "P2",
                    ViolationCode.VERSION_OWNERSHIP_MISMATCH,
                    None,
                    f"applied pair {(txn, cell)} has no final prepared record",
                )
            )
            continue
        _pts, writeset = prepared
        if writeset is None:
            out.append(
                Violation(
                    "P2",
                    ViolationCode.VERSION_OWNERSHIP_MISMATCH,
                    None,
                    f"applied pair {(txn, cell)} has an unknown writeset",
                )
            )
            continue
        for key, value in writeset:
            if (record.commit_ts, value) not in observed.versions(cell, key):
                out.append(
                    Violation(
                        "P2",
                        ViolationCode.VERSION_OWNERSHIP_MISMATCH,
                        None,
                        f"applied pair {(txn, cell)} wrote {key!r}={value!r} at "
                        f"{record.commit_ts} but no matching final version exists",
                    )
                )
    for (cell, key), entries in sorted(timeline.items()):
        for _seq, commit_ts, value in entries:
            if (commit_ts, value) not in observed.versions(cell, key):
                out.append(
                    Violation(
                        "P2",
                        ViolationCode.VERSION_OWNERSHIP_MISMATCH,
                        _seq,
                        f"reconstructed contribution {key!r}={value!r} at "
                        f"{commit_ts} is missing from {cell!r}'s final versions",
                    )
                )
    return out


def _read_ts_by_txn(observed: Observed) -> dict[str, int]:
    read_ts: dict[str, int] = {}
    for event in observed.events:
        if event.action == "begin":
            read_ts.setdefault(str(field(event, "txn")), int(field(event, "ts")))
    return read_ts


def _prepare_names_key(
    observed: Observed, txn: str, cell: str, key: str, limit: int
) -> bool:
    """Whether ``txn``'s prepare at ``cell`` wrote ``key``.

    The final prepared writeset is the primary evidence; when that record is
    gone (or carries no writeset), the transaction's own ``write`` events
    stand in.  Unknown evidence counts as naming the key.
    """
    prepared = observed._prepared.get(cell, {}).get(txn)
    if prepared is not None:
        _pts, writeset = prepared
        if writeset is None:
            return True
        return any(write_key == key for write_key, _value in writeset)
    writes = [
        str(field(event, "key"))
        for event in observed.events
        if event.action == "write"
        and event.seq < limit
        and str(field(event, "txn")) == txn
        and str(field(event, "cell")) == cell
    ]
    if not writes:
        return True  # unknown evidence counts as naming the key
    return key in writes


def _p3(observed: Observed) -> list[Violation]:
    out: list[Violation] = []
    read_ts_by_txn = _read_ts_by_txn(observed)
    timeline = applied_timeline(observed)
    for event in observed.events:
        if event.action != "read_ok":
            continue
        txn = str(field(event, "txn"))
        cell = str(field(event, "cell"))
        key = str(field(event, "key"))
        value = str(field(event, "value"))
        read_ts = read_ts_by_txn.get(txn)
        if read_ts is None:
            out.append(
                Violation(
                    "P3",
                    ViolationCode.READ_OK_NO_VERSION,
                    event.seq,
                    f"read_ok for {txn!r} has no begin event to supply read_ts",
                )
            )
            continue
        # A read may only return while no prepared write below its read_ts is
        # unresolved *at the read step*.  Resolution is the decide/abort
        # event ordering, not the final durable record.
        prepares_at_cell = [
            candidate
            for candidate in observed.events
            if candidate.action == "prepare"
            and str(field(candidate, "cell")) == cell
            and candidate.seq < event.seq
        ]
        for prepare in prepares_at_cell:
            ptxn = str(field(prepare, "txn"))
            pts = int(field(prepare, "pts"))
            if pts >= read_ts:
                continue
            # The record observed at the read step is the latest prepare for
            # this txn/cell; an earlier one was overwritten.
            if any(
                str(field(later, "txn")) == ptxn and later.seq > prepare.seq
                for later in prepares_at_cell
            ):
                continue
            if any(
                candidate.action == "abort"
                and str(field(candidate, "txn")) == ptxn
                and str(field(candidate, "cell")) == cell
                and prepare.seq < candidate.seq < event.seq
                for candidate in observed.events
            ):
                continue
            resolved_at_read = any(
                candidate.action in ("decide", "abort")
                and str(field(candidate, "txn")) == ptxn
                and candidate.seq < event.seq
                for candidate in observed.events
            )
            if resolved_at_read:
                continue
            if not _prepare_names_key(observed, ptxn, cell, key, event.seq):
                continue
            out.append(
                Violation(
                    "P3",
                    ViolationCode.READ_OK_UNDER_BARRIER,
                    event.seq,
                    f"read_ok {txn!r} returned {value!r} while unresolved "
                    f"prepared {ptxn!r} at {cell!r} names {key!r} (pts {pts})",
                )
            )
        preceding = [
            (commit_ts, entry_seq, entry_value)
            for (entry_seq, commit_ts, entry_value) in timeline.get((cell, key), ())
            if entry_seq < event.seq and commit_ts < read_ts
        ]
        if not preceding:
            out.append(
                Violation(
                    "P3",
                    ViolationCode.READ_OK_NO_VERSION,
                    event.seq,
                    f"read_ok {txn!r} for {cell!r}/{key!r} at read_ts {read_ts} "
                    "has no preceding applied version below the timestamp",
                )
            )
            continue
        greatest = max(preceding, key=lambda entry: (entry[0], entry[1]))
        if greatest[2] != value:
            out.append(
                Violation(
                    "P3",
                    ViolationCode.READ_OK_WRONG_VERSION,
                    event.seq,
                    f"read_ok {txn!r} returned {value!r} but the greatest "
                    f"applied version below {read_ts} is {greatest[2]!r} "
                    f"(commit_ts {greatest[0]})",
                )
            )
    return out


def _p4(observed: Observed) -> list[Violation]:
    out: list[Violation] = []
    for event in observed.events:
        if event.action != "apply":
            continue
        txn = str(field(event, "txn"))
        record = observed.decision(txn)
        if record is not None and record.decision == "abort":
            out.append(
                Violation(
                    "P4",
                    ViolationCode.APPLY_OF_ABORTED_TXN,
                    event.seq,
                    f"apply of {txn!r} at {field(event, 'cell')!r} follows an "
                    "abort decision",
                )
            )
    commit_timestamps = {
        record.commit_ts
        for record in observed._decisions.values()
        if record.decision == "commit"
    }
    for cell, keys_map in sorted(observed._versions.items()):
        for key, versions in sorted(keys_map.items()):
            for commit_ts, value in versions:
                if commit_ts not in commit_timestamps:
                    out.append(
                        Violation(
                            "P4",
                            ViolationCode.UNCOMMITTED_VERSION,
                            None,
                            f"version {cell!r}/{key!r}={value!r} at {commit_ts} "
                            "has no commit decision",
                        )
                    )
    return out


def _p5(observed: Observed) -> list[Violation]:
    out: list[Violation] = []
    held: set[str] = set()
    for event in observed.events:
        if event.action == "acquire" and field(event, "ok") is True:
            held.add(str(field(event, "owner")))
        elif event.action == "release":
            held.discard(str(field(event, "owner")))
        elif event.action == "crash":
            held.clear()
        elif event.action == "park":
            txn = str(field(event, "txn"))
            if txn in held:
                out.append(
                    Violation(
                        "P5",
                        ViolationCode.PARK_WHILE_HOLDING_SLOT,
                        event.seq,
                        f"{txn!r} parks while its owner still holds a slot",
                    )
                )
    if observed.status == "deadlock":
        requested = {
            str(field(event, "txn"))
            for event in observed.events
            if event.action in ("prepare", "decide", "abort")
        }
        prepared_txns = {
            txn for txns in observed._prepared.values() for txn in txns
        }
        unresolved = sorted(
            txn
            for txn in requested | prepared_txns
            if observed.decision(txn) is None
        )
        if unresolved:
            out.append(
                Violation(
                    "P5",
                    ViolationCode.DEADLOCK,
                    None,
                    f"deadlock with unresolved resolution-requested transactions "
                    f"{unresolved}",
                )
            )
    if observed.status == "budget_exhausted":
        out.append(
            Violation(
                "P5",
                ViolationCode.BUDGET_EXHAUSTED,
                None,
                "the run exhausted its step budget before completing",
            )
        )
    return out


def _p6(observed: Observed) -> list[Violation]:
    out: list[Violation] = []
    epoch_in_force = 0
    for event in observed.events:
        if event.action == "recover":
            epoch_in_force = event.epoch
            continue
        if event.action in _MUTATION_ACTIONS and event.epoch < epoch_in_force:
            out.append(
                Violation(
                    "P6",
                    ViolationCode.STALE_EPOCH_MUTATION,
                    event.seq,
                    f"{event.action} at epoch {event.epoch} follows recover at "
                    f"epoch {epoch_in_force}",
                )
            )
    decided: dict[str, list[Event]] = {}
    for event in observed.events:
        if event.action == "decide":
            decided.setdefault(str(field(event, "txn")), []).append(event)
    for txn, events in decided.items():
        for later_index, later in enumerate(events):
            later_pair = (field(later, "decision"), field(later, "cts"))
            for earlier in events[:later_index]:
                earlier_pair = (field(earlier, "decision"), field(earlier, "cts"))
                if earlier.epoch != later.epoch and earlier_pair != later_pair:
                    out.append(
                        Violation(
                            "P6",
                            ViolationCode.CROSS_EPOCH_DECISION_OVERWRITE,
                            later.seq,
                            f"{txn!r} decide at epoch {later.epoch} disagrees "
                            f"with an earlier decide at epoch {earlier.epoch}",
                        )
                    )
    return out


def _p7(observed: Observed) -> list[Violation]:
    out: list[Violation] = []
    seen_pairs: set[tuple[str, str]] = set()
    contributions: dict[tuple[str, str, str], int] = {}
    for event in observed.events:
        if event.action != "apply":
            continue
        txn = str(field(event, "txn"))
        cell = str(field(event, "cell"))
        pair = (txn, cell)
        if pair in seen_pairs:
            out.append(
                Violation(
                    "P7",
                    ViolationCode.DUPLICATE_APPLY,
                    event.seq,
                    f"repeated apply for {(txn, cell)}",
                )
            )
        seen_pairs.add(pair)
        prepared = observed._prepared.get(cell, {}).get(txn)
        if prepared is None:
            continue
        _pts, writeset = prepared
        if writeset is None:
            continue
        for key, _value in writeset:
            marker = (txn, cell, key)
            contributions[marker] = contributions.get(marker, 0) + 1
    for marker, total in sorted(contributions.items()):
        if total > 1:
            out.append(
                Violation(
                    "P7",
                    ViolationCode.DUPLICATE_VERSION,
                    None,
                    f"{marker} has {total} reconstructed contributions",
                )
            )
    for txn, replies in sorted(observed.acknowledgements().items()):
        if len(set(replies)) > 1:
            out.append(
                Violation(
                    "P7",
                    ViolationCode.INCONSISTENT_RETRIED_DECISION,
                    None,
                    f"retried replies for {txn!r} disagree: {list(replies)}",
                )
            )
    return out


def _p8(observed: Observed) -> list[Violation]:
    if any(event.action in ("crash", "recover") for event in observed.events):
        return []
    out: list[Violation] = []
    for event in observed.events:
        if event.action == "vote" and field(event, "yes") is False:
            out.append(
                Violation(
                    "P8",
                    ViolationCode.UNLAWFUL_NO_VOTE,
                    event.seq,
                    f"vote(no) for {field(event, 'txn')!r} at "
                    f"{field(event, 'cell')!r} on a fault-free trace",
                )
            )
    aborted: set[str] = set()
    for event in observed.events:
        if event.action == "abort":
            aborted.add(str(field(event, "txn")))
        elif event.action == "decide" and field(event, "decision") == "abort":
            aborted.add(str(field(event, "txn")))
    for txn, record in observed._decisions.items():
        if record.decision == "abort":
            aborted.add(txn)
    for txn in sorted(aborted):
        out.append(
            Violation(
                "P8",
                ViolationCode.UNLAWFUL_ABORT,
                None,
                f"{txn!r} aborts on a fault-free trace",
            )
        )
    for cell, txns in sorted(observed._prepared.items()):
        for txn in sorted(txns):
            record = observed.decision(txn)
            if record is None or record.decision != "commit":
                out.append(
                    Violation(
                        "P8",
                        ViolationCode.COMMIT_INCOMPLETE,
                        None,
                        f"prepared {txn!r} at {cell!r} has no commit decision",
                    )
                )
    voted_pairs: set[tuple[str, str]] = set()
    for event in observed.events:
        if event.action == "vote" and field(event, "yes") is True:
            voted_pairs.add((str(field(event, "txn")), str(field(event, "cell"))))
    for txn, cell in sorted(voted_pairs):
        prepared = observed._prepared.get(cell, {}).get(txn)
        if prepared is None:
            continue
        _pts, writeset = prepared
        record = observed.decision(txn)
        visible = (
            record is not None
            and record.decision == "commit"
            and (txn, cell) in observed._applied
            and writeset is not None
            and all(
                (record.commit_ts, value) in observed.versions(cell, key)
                for key, value in writeset
            )
        )
        if not visible:
            out.append(
                Violation(
                    "P8",
                    ViolationCode.ACKNOWLEDGED_WRITE_NOT_VISIBLE,
                    None,
                    f"voted-yes pair {(txn, cell)} is not visible after a "
                    "fault-free run",
                )
            )
    return out


# ----------------------------------------------------------------------
# Targeted gate
# ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TapeReport:
    """One gate tape's verdict."""

    id: str
    fixture_failures: tuple[Any, ...]
    trigger_present: bool
    vacuous: bool
    violations: tuple[Violation, ...]
    replay: ReplayReport | None
    status: str
    steps: int
    acknowledged: Mapping[str, tuple[str, ...]]
    error: str | None
    held_triggers: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return (
            self.error is None
            and self.status != "stall"
            and not self.fixture_failures
            and self.trigger_present
            and not self.vacuous
            and not self.violations
            and self.replay is not None
            and self.replay.identical
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "fixture_failures": [
                {
                    "expectation": getattr(failure, "expectation", ""),
                    "kind": getattr(failure, "kind", ""),
                    "detail": getattr(failure, "detail", ""),
                }
                for failure in self.fixture_failures
            ],
            "trigger_present": self.trigger_present,
            "vacuous": self.vacuous,
            "violations": [violation.to_dict() for violation in self.violations],
            "replay": None if self.replay is None else self.replay.to_dict(),
            "status": self.status,
            "steps": self.steps,
            "acknowledged": {
                txn: list(replies) for txn, replies in sorted(self.acknowledged.items())
            },
            "error": self.error,
            "ok": self.ok,
        }


@dataclass(frozen=True, slots=True)
class GateReport:
    """The targeted gate's verdict over all eight tapes."""

    tapes: tuple[TapeReport, ...]

    @property
    def ok(self) -> bool:
        return bool(self.tapes) and all(tape.ok for tape in self.tapes) and not any(
            tape.vacuous for tape in self.tapes
        )

    def tape(self, fixture_id: str) -> TapeReport:
        for tape in self.tapes:
            if tape.id == fixture_id:
                return tape
        raise KeyError(fixture_id)

    def to_dict(self) -> dict[str, object]:
        per_tape = {tape.id: list(tape.held_triggers) for tape in self.tapes}
        union = sorted({name for names in per_tape.values() for name in names})
        return {
            "ok": self.ok,
            "tapes": [tape.to_dict() for tape in self.tapes],
            "abstract_coverage": abstract_coverage(),
            "observed_triggers": {
                "source": OBSERVED_TRIGGER_SOURCE,
                "tapes": per_tape,
                "union": union,
            },
        }


def run_targeted(factory, replay_times: int = 3) -> GateReport:
    """Run C1-C3 and T1-T5 against ``factory`` and judge each tape."""
    from .tapes import tape_and_scene

    reports: list[TapeReport] = []
    for fixture in FIXTURES:
        reports.append(_run_tape(fixture, factory, replay_times, tape_and_scene))
    return GateReport(tuple(reports))


def _run_tape(fixture, factory, replay_count: int, build) -> TapeReport:
    tape, scene = build(fixture, factory)
    try:
        result = tape.run()
    except Exception as exc:  # boundary: one bad submission is a tape-level error
        return TapeReport(
            id=fixture.tape.id,
            fixture_failures=(),
            trigger_present=False,
            vacuous=False,
            violations=(),
            replay=None,
            status="error",
            steps=0,
            acknowledged=scene.acknowledged(),
            error=f"{type(exc).__name__}: {exc}",
        )

    run = result.run
    view = result.view()
    failures = fixture.expected.evaluate(view)
    trigger_expectations = tuple(
        expectation
        for expectation in fixture.expected.expectations
        if expectation.kind == "trigger"
    )
    held_triggers = tuple(
        expectation.name
        for expectation in trigger_expectations
        if _holds(expectation, view)
    )
    trigger_present = bool(trigger_expectations) and len(held_triggers) == len(
        trigger_expectations
    )
    acknowledged = scene.acknowledged()
    observed = Observed.from_run(
        run, result.runtime, tape.cells, tape.keys, acknowledged
    )
    violations = run_monitors(observed)
    replay = _replay(result, replay_count)
    error = run.error if run.status.value == "stall" else None
    return TapeReport(
        id=fixture.tape.id,
        fixture_failures=failures,
        trigger_present=trigger_present,
        vacuous=not trigger_present,
        violations=violations,
        replay=replay,
        status=run.status.value,
        steps=run.steps,
        acknowledged=acknowledged,
        error=error,
        held_triggers=held_triggers,
    )


def _holds(expectation, view) -> bool:
    try:
        return bool(expectation.holds(view))
    except Exception:
        return False


# ----------------------------------------------------------------------
# Corpus
# ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CorpusEntryReport:
    """One corpus trace's verdict."""

    id: str
    kind: str
    property: str
    trigger: tuple[Mapping[str, object], ...]
    acknowledged: tuple[Mapping[str, str], ...]
    intended_code: str | None
    violations: tuple[Violation, ...]
    trigger_present: bool
    matched: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "kind": self.kind,
            "property": self.property,
            "trigger": [dict(pattern) for pattern in self.trigger],
            "acknowledged": [dict(item) for item in self.acknowledged],
            "intended_code": self.intended_code,
            "violations": [violation.to_dict() for violation in self.violations],
            "trigger_present": self.trigger_present,
            "matched": self.matched,
            "ok": self.matched,
        }


@dataclass(frozen=True, slots=True)
class CorpusReport:
    """The corpus verdict, carrying no submission-observed data."""

    entries: tuple[CorpusEntryReport, ...]

    @property
    def ok(self) -> bool:
        return len(self.entries) == 16 and all(entry.matched for entry in self.entries)

    def entry(self, entry_id: str) -> CorpusEntryReport:
        for entry in self.entries:
            if entry.id == entry_id:
                return entry
        raise KeyError(entry_id)

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "entries": [entry.to_dict() for entry in self.entries],
            "abstract_coverage": abstract_coverage(),
        }


def check_corpus() -> CorpusReport:
    """Judge every legal and near-miss corpus trace with the monitors."""
    from .corpus import load_corpus, trigger_present

    corpus = load_corpus()
    reports: list[CorpusEntryReport] = []
    for entry in corpus.entries:
        observed = Observed.from_state(
            entry.events,
            entry.state,
            entry.acknowledged,
            cells=entry.cells,
            keys=entry.keys,
            status=entry.status,
        )
        violations = run_monitors(observed)
        present = trigger_present(entry.events, entry.trigger, entry.trigger_order)
        if entry.kind == "legal":
            matched = present and not violations
        else:
            matched = present and any(
                violation.property == entry.property
                and violation.code == entry.intended_code
                for violation in violations
            )
        reports.append(
            CorpusEntryReport(
                id=entry.id,
                kind=entry.kind,
                property=entry.property,
                trigger=tuple(dict(pattern) for pattern in entry.trigger),
                acknowledged=tuple(dict(item) for item in entry.acknowledged),
                intended_code=entry.intended_code,
                violations=violations,
                trigger_present=present,
                matched=matched,
            )
        )
    return CorpusReport(tuple(reports))
