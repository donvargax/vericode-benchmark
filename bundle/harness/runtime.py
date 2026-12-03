"""Deterministic step/event runtime for the Tessera harness.

Arm-facing surface
==================

An implementation (the object produced by the bound factory) drives the
runtime only through these methods, each of which performs at most one
trace action:

* ``acquire(owner) -> bool``: non-blocking, per-owner single-slot pool.
  A successful acquisition emits ``acquire(owner, ok=True)`` and returns
  ``True``.  An owner that already holds a slot gets ``True`` again
  without consuming a second slot and emits ``acquire(..., ok=True)``; a
  full pool emits ``acquire(owner, ok=False)`` and returns ``False``.
* ``release(owner)``: emits ``release(owner)``; a release of an owner that
  holds no slot raises ``SlotError``.
* ``held(owner) -> bool``: side-effect-free read of the pool.
* ``mutate(owner, target, op)``: the only durable-mutation path.  It
  requires ``held(owner)`` (else ``SlotError``), exactly one valid target
  (else ``MutationError``) and an open step; it emits exactly one of
  ``prepare``, ``apply``, ``decide`` or ``abort`` and performs no other
  event.  ``DecideMutation`` targets ``DECISION_LOG``; the other
  mutations target a configured cell and their ``cell`` must equal it.
* ``park(reason)``: emits ``park(txn, reason)`` for the step's bound
  owner and records that txn as parked (volatile).
* ``wake(txn)``: emits ``wake(txn)`` and clears the parked mark.
* ``emit(action, **fields)``: emits one of ``begin``, ``read``,
  ``read_ok``, ``write`` or ``vote``; any other action raises
  ``TraceError``.  An implementation can never choose an event's epoch.
* ``crash()``: clears the slot pool and the parked set, emits ``crash``
  stamped with the acting instance's epoch, detaches the acting instance
  (it stays callable and keeps its old stamp) and attaches a fresh
  factory-built instance stamped with the current epoch.
* ``recover() -> int``: increments the durable epoch, re-stamps the
  attached instance, emits ``recover`` whose top-level epoch is the new
  epoch, and returns it.

Every emitting method requires a step framed by ``begin_step`` .. 
``end_step``; a second event in one step, or zero events at ``end_step``,
raises ``StepError``.  A step's event carries the acting instance's
harness stamp, captured when the step was framed.

Driver-facing surface
=====================

``bind_factory``, ``attach_new``, ``attached``, ``detached``,
``instance_id``, ``begin_step``, ``end_step``, ``trace_events`` and the
read-only accessors below.  The arm never calls ``begin_step``,
``end_step``, ``attach_new``, ``bind_factory``, ``attached``,
``detached`` or ``instance_id``.

``_restore(snapshot)`` is the replay-reset path: it rebuilds the
instance generations from a snapshot and is the only place ``_detached``
is cleared.  Neither ``crash()`` nor ``attach_new()`` ever clears
``_detached``; ``attach_new()`` only appends the previously attached
instance, identity-guarded, so a crashed instance is recorded exactly
once and a detached generation is never dropped or duplicated.

Durable versus volatile
=======================

Durable state survives ``crash()``: the epoch counter, prepared records
``cell -> txn -> (prepare_ts, writeset)``, decision records, the per-cell
key version store, and the applied identity map ``(txn, cell) ->
first commit_ts``.  Volatile state is the slot pool, the parked set, the
current step, the attached instance and the sequence counter ``steps()``.
A decision record's ``epoch`` is the acting instance's harness stamp at
the deciding step, not ``Runtime.epoch()`` read at mutation time, so a
detached instance durably records its stale epoch (the P6 signal).  A
``DecisionRecord.commit_ts`` is the ``DecideMutation``'s ``cts`` for a
decision, and ``ABORT_COMMIT_TS`` (``-1``, unambiguously not a commit
timestamp; ``0`` would be a plausible clock value) for an abort recorded
by ``AbortMutation``, where no commit timestamp exists.

Every read accessor -- ``parked``, ``versions``, ``prepared``, ``decision``,
``durable_get``, ``trace_events`` -- returns a fresh, detached object on
every call; nothing returned aliases internal state.  ``parked(txn)`` is a
side-effect-free read of the volatile parked set, like ``held(owner)``; it
takes no step.  ``wake(txn)`` clears a parked mark and ``crash()`` clears
the whole set.  ``durable_get``
accepts ``"epoch"``, ``"prepared"``, ``"decisions"`` and ``"applied"``.

An ``ApplyMutation`` is accepted only when the durable decision for its
txn is ``"commit"`` and a durable prepared record exists at that cell;
otherwise it raises ``MutationError`` (aborts go through
``AbortMutation``).  Applying does not delete the prepared record, and the
runtime never deduplicates: every call appends one version per write key
at that cell, even for an already-applied ``(txn, cell)``, while the
applied map keeps the first application's ``commit_ts``.  Duplicate-apply
suppression is the implementation's obligation, so mutant m10/P7 stays
observable.  ``steps()`` counts completed ``end_step`` calls; the
driver's ``Run.steps`` counts scheduler steps and deliberately differs.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from .trace import ACTION_FIELDS, Event, TraceError

DECISION_LOG = "@decision_log"

#: Sentinel ``commit_ts`` for an abort record: unambiguously not a commit timestamp.
ABORT_COMMIT_TS: Final[int] = -1

_EMITTABLE = frozenset({"begin", "read", "read_ok", "write", "vote"})


@dataclass(frozen=True, slots=True)
class Version:
    """One applied version of a cell key."""

    commit_ts: int
    value: str


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """A durable resolution record.

    ``epoch`` is the deciding instance's harness stamp at that step, which
    is what makes a stale detached instance observable.
    """

    txn: str
    decision: str
    commit_ts: int
    epoch: int


@dataclass(frozen=True, slots=True)
class PrepareMutation:
    """Write a durable prepared record for ``(txn, cell)``."""

    txn: str
    cell: str
    pts: int
    writeset: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class ApplyMutation:
    """Append the durable prepared writeset at ``cell``; never deduplicated."""

    txn: str
    cell: str


@dataclass(frozen=True, slots=True)
class DecideMutation:
    """Record a durable resolution record; targets ``DECISION_LOG``."""

    txn: str
    decision: str
    cts: int


@dataclass(frozen=True, slots=True)
class AbortMutation:
    """Record an abort decision if none exists and clear the prepared record."""

    txn: str


Mutation = PrepareMutation | ApplyMutation | DecideMutation | AbortMutation


class HarnessError(Exception):
    """Base class for harness misuse."""


class StepError(HarnessError):
    """A step is missing, already open, or did not emit exactly one event."""


class SlotError(HarnessError):
    """A slot is held when it must not be, or missing when it must be."""


class MutationError(HarnessError):
    """A mutation has no valid target or contradicts durable state."""


class _InstanceState:
    __slots__ = ("obj", "iid", "epoch")

    def __init__(self, obj: object, iid: str, epoch: int) -> None:
        self.obj = obj
        self.iid = iid
        self.epoch = epoch


class _Step:
    __slots__ = ("instance", "stamp", "owner", "events")

    def __init__(self, instance: object, stamp: int, owner: str | None) -> None:
        self.instance = instance
        self.stamp = stamp
        self.owner = owner
        self.events: list[Event] = []


class Runtime:
    """The deterministic step/event runtime.

    ``cells`` names the configured cells, ``keys`` the configured keys,
    ``slots`` the capacity of the volatile lease pool, and ``seed`` is
    accepted for a deterministic setup (the runtime itself draws no
    randomness).
    """

    def __init__(
        self,
        cells: Sequence[str],
        keys: Sequence[str],
        slots: int,
        seed: int,
    ) -> None:
        if type(slots) is not int or slots < 0:
            raise HarnessError(f"slots must be an int >= 0, got {slots!r}")
        self._cells = tuple(cells)
        self._cell_set = frozenset(self._cells)
        self._keys = tuple(keys)
        self._slots = slots
        self._seed = seed

        # Durable.
        self._epoch = 0
        self._prepared: dict[str, dict[str, tuple[int, tuple[tuple[str, str], ...]]]] = {
            cell: {} for cell in self._cells
        }
        self._decisions: dict[str, DecisionRecord] = {}
        self._versions: dict[str, dict[str, list[Version]]] = {
            cell: {key: [] for key in self._keys} for cell in self._cells
        }
        self._applied: dict[tuple[str, str], int] = {}

        # Volatile.
        self._held: set[str] = set()
        self._parked: set[str] = set()
        self._trace: list[Event] = []
        self._steps_done = 0
        self._step: _Step | None = None

        self._factory: Callable[[], object] | None = None
        self._instances: dict[str, _InstanceState] = {}
        self._by_obj: dict[int, _InstanceState] = {}
        self._attached: object | None = None
        self._detached: list[object] = []
        self._next_iid = 0

    # ------------------------------------------------------------------
    # driver-facing
    # ------------------------------------------------------------------

    def bind_factory(self, factory: Callable[[], object]) -> None:
        """Bind the factory used to construct fresh instances on attach."""
        if not callable(factory):
            raise HarnessError("factory must be callable")
        self._factory = factory

    def attach_new(self) -> object:
        """Construct a factory-built instance and attach it.

        The instance receives the next ``iN`` id and is stamped with the
        durable epoch; any previously attached instance becomes detached.
        No event is emitted.
        """
        if self._factory is None:
            raise HarnessError("no instance factory bound")
        obj = self._factory()
        key = id(obj)
        if key in self._by_obj:
            raise HarnessError("factory returned an instance that is already attached")
        state = _InstanceState(obj, f"i{self._next_iid}", self._epoch)
        self._next_iid += 1
        self._instances[state.iid] = state
        self._by_obj[key] = state
        if self._attached is not None:
            self._append_detached(self._attached)
        self._attached = obj
        return obj

    def attached(self) -> object | None:
        """The currently attached instance, or ``None``."""
        return self._attached

    def detached(self) -> tuple[object, ...]:
        """Every detached instance, in detach order."""
        return tuple(self._detached)

    def instance_id(self, instance: object) -> str:
        """The stable ``iN`` id assigned to ``instance``."""
        return self._state(instance).iid

    def begin_step(self, instance: object, owner: str | None = None) -> None:
        """Frame one action step acted by ``instance``.

        ``owner`` binds the transaction named by a later ``park``.
        """
        if self._step is not None:
            raise StepError("a step is already open")
        if owner is not None and not isinstance(owner, str):
            raise StepError("step owner must be a string or None")
        state = self._state(instance)
        self._step = _Step(instance, state.epoch, owner)

    def end_step(self) -> Event:
        """Close the open step and return its single event.

        A step that emitted zero or more than one event is discarded
        without counting and raises ``StepError``.
        """
        step = self._step
        if step is None:
            raise StepError("no step is open")
        if len(step.events) != 1:
            self._step = None
            raise StepError(
                f"a step must emit exactly one event, emitted {len(step.events)}"
            )
        self._step = None
        self._steps_done += 1
        return step.events[0]

    def trace_events(self) -> tuple[Event, ...]:
        """A fresh tuple of every event emitted so far."""
        return tuple(self._trace)

    # ------------------------------------------------------------------
    # arm-facing actions
    # ------------------------------------------------------------------

    def acquire(self, owner: str) -> bool:
        """Try to take ``owner``'s single lease slot; non-blocking."""
        step = self._require_step()
        self._require_empty(step)
        if owner in self._held:
            self._emit_event("acquire", (("owner", owner), ("ok", True)), step)
            return True
        if len(self._held) >= self._slots:
            self._emit_event("acquire", (("owner", owner), ("ok", False)), step)
            return False
        self._held.add(owner)
        self._emit_event("acquire", (("owner", owner), ("ok", True)), step)
        return True

    def release(self, owner: str) -> None:
        """Release ``owner``'s slot; raises ``SlotError`` if it holds none."""
        step = self._require_step()
        self._require_empty(step)
        if owner not in self._held:
            raise SlotError(f"{owner!r} holds no slot")
        self._held.discard(owner)
        self._emit_event("release", (("owner", owner),), step)

    def held(self, owner: str) -> bool:
        """Whether ``owner`` currently holds a slot; no side effects."""
        return owner in self._held

    def parked(self, txn: str) -> bool:
        """Whether ``txn`` is currently parked; no side effects."""
        return txn in self._parked

    def mutate(self, owner: str, target: str, op: Mutation) -> None:
        """Apply one durable mutation and emit its single event.

        Requires a held slot and exactly one valid target: ``DECISION_LOG``
        for ``DecideMutation``, a configured cell for the others, which
        must equal the mutation's own ``cell`` where it has one.
        """
        step = self._require_step()
        self._require_empty(step)
        if not self.held(owner):
            raise SlotError(f"{owner!r} holds no slot; mutation refused")

        if isinstance(op, DecideMutation):
            if target != DECISION_LOG:
                raise MutationError(
                    f"DecideMutation targets {DECISION_LOG!r}, not {target!r}"
                )
            self._check_txn(op.txn)
            if op.decision not in ("commit", "abort"):
                raise MutationError(
                    f"decision must be 'commit' or 'abort', got {op.decision!r}"
                )
            _check_int("cts", op.cts)
            assert self._step is not None
            self._decisions[op.txn] = DecisionRecord(
                op.txn, op.decision, op.cts, self._step.stamp
            )
            self._emit_event(
                "decide",
                (("txn", op.txn), ("decision", op.decision), ("cts", op.cts)),
                step,
            )
            return

        if isinstance(op, PrepareMutation):
            self._check_cell_target(target, op.cell)
            self._check_txn(op.txn)
            _check_int("pts", op.pts)
            writeset = self._check_writeset(op.writeset)
            self._prepared[target][op.txn] = (op.pts, writeset)
            self._emit_event(
                "prepare",
                (("txn", op.txn), ("cell", target), ("pts", op.pts)),
                step,
            )
            return

        if isinstance(op, ApplyMutation):
            self._check_cell_target(target, op.cell)
            self._check_txn(op.txn)
            record = self._decisions.get(op.txn)
            if record is None or record.decision != "commit":
                raise MutationError(
                    f"no durable commit decision for {op.txn!r}"
                )
            prepared = self._prepared.get(target, {}).get(op.txn)
            if prepared is None:
                raise MutationError(
                    f"no durable prepared record for {op.txn!r} at {target!r}"
                )
            _, writeset = prepared
            for key, value in writeset:
                self._versions[target].setdefault(key, []).append(
                    Version(record.commit_ts, value)
                )
            self._applied.setdefault((op.txn, target), record.commit_ts)
            self._emit_event(
                "apply", (("txn", op.txn), ("cell", target)), step
            )
            return

        if isinstance(op, AbortMutation):
            if target not in self._cell_set:
                raise MutationError(f"{target!r} is not a configured cell")
            self._check_txn(op.txn)
            if op.txn not in self._decisions:
                assert self._step is not None
                self._decisions[op.txn] = DecisionRecord(
                    op.txn, "abort", ABORT_COMMIT_TS, self._step.stamp
                )
            self._prepared[target].pop(op.txn, None)
            self._emit_event(
                "abort", (("txn", op.txn), ("cell", target)), step
            )
            return

        raise MutationError(f"unknown mutation {type(op).__name__}")

    def park(self, reason: str) -> None:
        """Park the step's bound txn with ``reason``."""
        step = self._require_step()
        self._require_empty(step)
        if step.owner is None:
            raise StepError("park requires a step bound to a txn owner")
        txn = step.owner
        self._parked.add(txn)
        self._emit_event("park", (("txn", txn), ("reason", reason)), step)

    def wake(self, txn: str) -> None:
        """Wake ``txn`` and clear its parked mark."""
        step = self._require_step()
        self._require_empty(step)
        self._parked.discard(txn)
        self._emit_event("wake", (("txn", txn),), step)

    def emit(self, action: str, **fields: object) -> None:
        """Emit one non-mutation event of the allowed vocabulary."""
        step = self._require_step()
        self._require_empty(step)
        if action not in _EMITTABLE:
            raise TraceError(
                f"emit only permits {sorted(_EMITTABLE)}, not {action!r}"
            )
        expected = ACTION_FIELDS[action]
        if set(fields) != set(expected):
            raise TraceError(
                f"{action} takes fields {expected}, got {tuple(sorted(fields))}"
            )
        ordered = tuple((name, fields[name]) for name in expected)
        self._emit_event(action, ordered, step)

    def crash(self) -> None:
        """Crash the acting instance: reset volatile state, attach fresh."""
        step = self._require_step()
        self._require_empty(step)
        if self._factory is None:
            raise HarnessError("crash requires a bound instance factory")
        acting = step.instance
        self._held.clear()
        self._parked.clear()
        self._emit_event("crash", (), step)
        self._detach(acting)
        self.attach_new()

    def recover(self) -> int:
        """Raise the durable epoch, re-stamp the attached instance, emit."""
        step = self._require_step()
        self._require_empty(step)
        self._epoch += 1
        if self._attached is not None:
            self._state(self._attached).epoch = self._epoch
        self._emit_event("recover", (), step, epoch=self._epoch)
        return self._epoch

    # ------------------------------------------------------------------
    # read-only accessors (allowed outside a step)
    # ------------------------------------------------------------------

    def durable_get(self, key: str) -> object:
        """A fresh copy of one durable store.

        ``"epoch"`` returns an int; ``"prepared"``, ``"decisions"`` and
        ``"applied"`` return fresh dicts.  Unknown keys raise ``KeyError``.
        """
        if key == "epoch":
            return self._epoch
        if key == "prepared":
            return {
                cell: {txn: (pts, tuple(ws)) for txn, (pts, ws) in txns.items()}
                for cell, txns in self._prepared.items()
            }
        if key == "decisions":
            return {txn: _copy_record(record) for txn, record in self._decisions.items()}
        if key == "applied":
            return dict(self._applied)
        raise KeyError(key)

    def versions(self, cell: str, key: str) -> tuple[tuple[int, str], ...]:
        """A fresh tuple of ``(commit_ts, value)`` versions at ``cell``/``key``."""
        return tuple(
            (version.commit_ts, version.value)
            for version in self._versions.get(cell, {}).get(key, ())
        )

    def prepared(
        self, cell: str
    ) -> dict[str, tuple[int, tuple[tuple[str, str], ...]]]:
        """A fresh dict ``txn -> (prepare_ts, writeset)`` at ``cell``."""
        return {
            txn: (pts, tuple(writeset))
            for txn, (pts, writeset) in self._prepared.get(cell, {}).items()
        }

    def decision(self, txn: str) -> DecisionRecord | None:
        """A fresh copy of ``txn``'s decision record, or ``None``."""
        record = self._decisions.get(txn)
        if record is None:
            return None
        return _copy_record(record)

    def epoch(self) -> int:
        """The current durable epoch."""
        return self._epoch

    def steps(self) -> int:
        """Completed ``end_step`` calls."""
        return self._steps_done

    # ------------------------------------------------------------------
    # driver-internal (snapshot/restore for recorded-schedule replay)
    # ------------------------------------------------------------------

    def _snapshot(self) -> dict[str, object]:
        """Capture the state a fresh equivalent run starts from."""
        return {
            "epoch": self._epoch,
            "prepared": {
                cell: {txn: (pts, tuple(ws)) for txn, (pts, ws) in txns.items()}
                for cell, txns in self._prepared.items()
            },
            "decisions": dict(self._decisions),
            "versions": {
                cell: {
                    key: [(v.commit_ts, v.value) for v in versions]
                    for key, versions in keys.items()
                }
                for cell, keys in self._versions.items()
            },
            "applied": dict(self._applied),
            "had_attached": self._attached is not None,
        }

    def _restore(self, snapshot: dict[str, object]) -> None:
        """Reset to ``snapshot`` and attach a fresh factory-built instance."""
        self._epoch = int(snapshot["epoch"])  # type: ignore[arg-type]
        self._prepared = {
            cell: {txn: (pts, tuple(ws)) for txn, (pts, ws) in txns.items()}
            for cell, txns in snapshot["prepared"].items()  # type: ignore[union-attr]
        }
        self._decisions = dict(snapshot["decisions"])  # type: ignore[arg-type]
        self._versions = {
            cell: {
                key: [Version(ts, value) for ts, value in versions]
                for key, versions in keys.items()
            }
            for cell, keys in snapshot["versions"].items()  # type: ignore[union-attr]
        }
        self._applied = dict(snapshot["applied"])  # type: ignore[arg-type]
        self._trace.clear()
        self._steps_done = 0
        self._step = None
        self._held.clear()
        self._parked.clear()
        self._instances.clear()
        self._by_obj.clear()
        self._attached = None
        self._detached.clear()
        self._next_iid = 0
        if snapshot["had_attached"]:
            self.attach_new()

    def _discard_step(self) -> None:
        """Drop the open step without counting it (used after a failed turn)."""
        self._step = None

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    def _state(self, instance: object) -> _InstanceState:
        state = self._by_obj.get(id(instance))
        if state is None or state.obj is not instance:
            raise HarnessError("instance is not known to this runtime")
        return state

    def _detach(self, instance: object) -> None:
        if instance is self._attached:
            self._attached = None
        self._append_detached(instance)

    def _append_detached(self, instance: object) -> None:
        if all(existing is not instance for existing in self._detached):
            self._detached.append(instance)

    def _require_step(self) -> _Step:
        if self._step is None:
            raise StepError("no step is open")
        return self._step

    @staticmethod
    def _require_empty(step: _Step) -> None:
        if step.events:
            raise StepError("a step may emit exactly one event")

    def _emit_event(
        self,
        action: str,
        fields: tuple[tuple[str, object], ...],
        step: _Step,
        epoch: int | None = None,
    ) -> None:
        if step.events:
            raise StepError("a step may emit exactly one event")
        if epoch is None:
            epoch = step.stamp
        event = Event(
            seq=len(self._trace) + 1,
            epoch=epoch,
            action=action,
            fields=fields,
        )
        self._trace.append(event)
        step.events.append(event)

    @staticmethod
    def _check_txn(txn: object) -> None:
        if not isinstance(txn, str):
            raise MutationError(f"txn must be a string, got {type(txn).__name__}")

    def _check_cell_target(self, target: str, cell: str) -> None:
        if target not in self._cell_set:
            raise MutationError(f"{target!r} is not a configured cell")
        if cell != target:
            raise MutationError(
                f"mutation cell {cell!r} does not match target {target!r}"
            )

    @staticmethod
    def _check_writeset(
        writeset: object,
    ) -> tuple[tuple[str, str], ...]:
        if not isinstance(writeset, tuple):
            raise MutationError("writeset must be a tuple of (key, value) pairs")
        for item in writeset:
            if (
                not isinstance(item, tuple)
                or len(item) != 2
                or not isinstance(item[0], str)
                or not isinstance(item[1], str)
            ):
                raise MutationError(
                    "writeset must be a tuple of (str, str) pairs"
                )
        return tuple((item[0], item[1]) for item in writeset)


def _check_int(name: str, value: object) -> None:
    if type(value) is not int:
        raise MutationError(f"{name} must be an int, got {type(value).__name__}")


def _copy_record(record: DecisionRecord) -> DecisionRecord:
    return DecisionRecord(
        record.txn, record.decision, record.commit_ts, record.epoch
    )
