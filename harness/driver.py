"""Fair cooperative driver over generator-based client conversations.

Request protocol
================

A task is one long-lived generator registered with a stable name, a
primary txn and a factory function that returns the generator.  A
scheduler turn resumes the generator with the previous request's result
(``None`` on the first turn); the generator yields one request and the
turn executes at most that one request, emitting exactly one trace event.
A request is one of:

``Begin(txn, ts)``, ``Read(txn, cell, key)``, ``ReadOk(txn, cell, key,
value)``, ``Write(txn, cell, key)``, ``Vote(txn, cell, yes)`` -- executed
through ``Runtime.emit`` with exactly those fields;

``Prepare(owner, txn, cell, pts, writeset)``, ``Apply(owner, txn, cell)``,
``Decide(owner, txn, decision, cts)``, ``AbortCell(owner, txn, cell)`` --
executed through ``Runtime.mutate`` with the matching mutation; ``Decide``
targets ``DECISION_LOG`` and the others target ``cell``;

``Acquire(owner)`` (result is the pool's bool), ``Release(owner)``,
``Park(txn, reason)``, ``Wake(txn)``, ``Recover()`` (result is the new
epoch) and ``Crash()``; and ``RequestResolution(txn)``, a driver-only
sentinel that marks ``txn`` resolution-requested without an event or a
step.

``RequestResolution`` is a driver-only sentinel, never a trace event and
never a scheduler step.  It is legal only for a txn whose ``Begin``
already executed; the driver marks that txn resolution-requested before
any durable decision and resumes the same generator with ``None`` for the
turn's real request, which is then processed under the ordinary rules
below.  A ``RequestResolution`` for an unbegun txn is a ``STALL``, as is
one from a pump, and a generator that yields the sentinel more than 64
times in one turn stalls rather than hanging the driver without steps.

``Retry`` is a driver-only sentinel, never a trace event and never a
scheduler step.  It is legal only at the end of the same turn in which a
``Park`` request executed for that task; the driver consumes it and
suspends the task at that yield until a matching ``Wake``.  A ``Retry``
without that same-turn ``Park`` witness -- including a ``Retry`` as the
turn's first yield -- is a ``STALL``, as is a ``Retry`` from a pump.

A ``Park`` suspends the task on its txn: it is not selected again until a
``Wake(txn)`` executes.  A pump entry is one attached or detached
instance.  A pump invocation is the generator returned by
``instance.pump()``; a pump turn resumes the live invocation exactly once
(sending the previous request's result), executes that one request if
any, and re-appends the entry.  A new invocation starts only after the
previous one returned.  A return without ever yielding a request is
``Idle`` (one counted step, no event); a return after yielding at least
one request is ``Ok``, whose returning turn is likewise counted and
emits no event.  Detached instances stay scheduled, so their events carry
their stale epoch.

Selection
=========

The runnable set holds non-parked, non-finished task entries plus one
pump entry per attach generation.  The initial order is task registration
order followed by pumps in instance-id order, shuffled by
``random.Random(seed).shuffle`` when ``seed`` is not ``None``.  Each step
pops the left entry and re-appends it when still runnable, so every
continuously runnable entry is visited at least once per ``N`` steps
where ``N`` is the runnable count; ``window`` records the promised ``W``.

Crash sequence
==============

Executing ``Crash`` runs ``Runtime.crash()``, then drives the freshly
attached instance's ``recover()`` generator to ``StopIteration`` as a
priority continuation under the one-request-per-step discipline (a
recovery continuation that parks is a deadlock, not a stall), then
re-issues every in-flight task exactly once in registration order --
including parked and retry-suspended tasks, whose suspension the crash
clears -- and finally resumes the fair policy.  A crash yielded during
the sequence itself, from the recovery continuation or from a reissued
task's turn, hands control to that nested sequence: the nested sequence
runs the recovery and reissue, and the enclosing phase stops immediately
after it, so no task receives a second reissue turn in the outer phase.
Recovery and reissue steps count toward ``Run.steps`` but are implicit:
they are part of the recorded crash step, so ``Run.schedule`` records
only fair-policy turns.

Status
======

``STALL`` -- a ``Retry`` without its same-turn ``Park`` witness, a pump
yielding ``Retry`` or ``RequestResolution``, a ``RequestResolution`` for
an unbegun txn or one repeated past its bound, or a request step that
does not produce exactly one event; ``error`` names it.  ``DEADLOCK`` --
no task is runnable, no pump has a live invocation, every pump's last
completed invocation was ``Idle``, and either (a) a started,
resolution-requested txn is unresolved with no durable decision --
reachable through ``RequestResolution`` before any durable decision -- or
(b) a started task can never run because no ``Wake`` source exists.  The
driver reports ``DEADLOCK`` for either quiescent case; the P5 sub-check
counts (a).  ``COMPLETED`` -- every task ended
and every pump's last completed invocation was ``Idle`` with no live
invocation and no unresolved resolution-requested txn.
``BUDGET_EXHAUSTED`` -- ``steps`` reached ``budget`` first.  ``Run.steps``
counts every scheduler step, including each pump turn and each ``Idle``
no-op.

Replay
======

``Run.schedule`` labels are ``task:<name>`` and ``pump:<instance_id>``.
``replay(schedule)`` runs the recorded labels in order on a fresh
equivalent setup without fair selection; a label that is not currently
runnable raises ``DriverError``, and the replay must reproduce equal
trace bytes and step count.  A driver that has already run (or replayed)
restores the state captured before its first run, so replay is repeatable.

The driver reads no time, no environment and no unseeded randomness, and
no unordered iteration affects order.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from enum import Enum

from .runtime import (
    DECISION_LOG,
    AbortMutation,
    ApplyMutation,
    DecideMutation,
    HarnessError,
    PrepareMutation,
    Runtime,
)
from .trace import Event, encode


class DriverError(HarnessError):
    """A replay label is not runnable or a schedule is malformed."""


@dataclass(frozen=True, slots=True)
class Begin:
    txn: str
    ts: int


@dataclass(frozen=True, slots=True)
class Read:
    txn: str
    cell: str
    key: str


@dataclass(frozen=True, slots=True)
class ReadOk:
    txn: str
    cell: str
    key: str
    value: str


@dataclass(frozen=True, slots=True)
class Write:
    txn: str
    cell: str
    key: str


@dataclass(frozen=True, slots=True)
class Prepare:
    owner: str
    txn: str
    cell: str
    pts: int
    writeset: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Vote:
    txn: str
    cell: str
    yes: bool


@dataclass(frozen=True, slots=True)
class Decide:
    owner: str
    txn: str
    decision: str
    cts: int


@dataclass(frozen=True, slots=True)
class Apply:
    owner: str
    txn: str
    cell: str


@dataclass(frozen=True, slots=True)
class AbortCell:
    owner: str
    txn: str
    cell: str


@dataclass(frozen=True, slots=True)
class Acquire:
    owner: str


@dataclass(frozen=True, slots=True)
class Release:
    owner: str


@dataclass(frozen=True, slots=True)
class Park:
    txn: str
    reason: str


@dataclass(frozen=True, slots=True)
class Wake:
    txn: str


@dataclass(frozen=True, slots=True)
class Recover:
    pass


@dataclass(frozen=True, slots=True)
class Crash:
    pass


@dataclass(frozen=True, slots=True)
class RequestResolution:
    """A driver-only sentinel: mark ``txn`` resolution-requested; no event, no step."""

    txn: str


@dataclass(frozen=True, slots=True)
class Retry:
    """A task-only sentinel: no event, no step; legal only after a ``Park``."""

    pass


class RunStatus(str, Enum):
    COMPLETED = "completed"
    BUDGET_EXHAUSTED = "budget_exhausted"
    DEADLOCK = "deadlock"
    STALL = "stall"


@dataclass(frozen=True, slots=True)
class Run:
    trace: tuple[Event, ...]
    schedule: tuple[str, ...]
    steps: int
    status: RunStatus
    window: int
    error: str | None = None

    def trace_bytes(self) -> bytes:
        """The trace as canonical JSON Lines bytes, one newline per event."""
        return "".join(encode(event) + "\n" for event in self.trace).encode("utf-8")


class _TaskEntry:
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name


class _PumpEntry:
    __slots__ = ("iid",)

    def __init__(self, iid: str) -> None:
        self.iid = iid


class _TaskState:
    __slots__ = (
        "name",
        "txn",
        "call",
        "gen",
        "send_value",
        "pending",
        "suspended",
        "started_gen",
        "done",
        "park_witness",
    )

    def __init__(self, name: str, txn: str, call: Callable[[], object]) -> None:
        self.name = name
        self.txn = txn
        self.call = call
        self.gen = call()
        self.send_value: object = None
        self.pending: object | None = None
        self.suspended: str | None = None
        self.started_gen = False
        self.done = False
        self.park_witness = False


_NOT_STARTED = object()
_RESOLUTION_SENTINEL_LIMIT = 64


class Driver:
    """Run registered client conversations against one runtime."""

    def __init__(
        self,
        runtime: Runtime,
        *,
        window: int = 8,
        budget: int = 2000,
        seed: int | None = None,
    ) -> None:
        if type(window) is not int or window < 1:
            raise DriverError(f"window must be an int >= 1, got {window!r}")
        if type(budget) is not int or budget < 0:
            raise DriverError(f"budget must be an int >= 0, got {budget!r}")
        if seed is not None and type(seed) is not int:
            raise DriverError(f"seed must be an int or None, got {seed!r}")
        self._runtime = runtime
        self._window = window
        self._budget = budget
        self._seed = seed

        self._task_specs: list[tuple[str, str, Callable[[], object]]] = []
        self._tasks: list[_TaskState] = []
        self._tasks_by_name: dict[str, _TaskState] = {}
        self._queue: list[_TaskEntry | _PumpEntry] = []
        self._pump_ids: set[str] = set()
        self._pump_instances: dict[str, object] = {}
        self._pump_gens: dict[str, object | None] = {}
        self._pump_send: dict[str, object] = {}
        self._pump_yielded: dict[str, bool] = {}
        self._pump_last_idle: dict[str, bool] = {}
        self._schedule: list[str] = []
        self._sched_steps = 0
        self._started: set[str] = set()
        self._resolution_requested: set[str] = set()
        self._stall: str | None = None
        self._deadlock = False
        self._snapshot: dict[str, object] | None = None

    # ------------------------------------------------------------------
    # registration
    # ------------------------------------------------------------------

    def add_task(
        self,
        name: str,
        txn: str,
        call: Callable[[], Generator[object, object, object]],
    ) -> None:
        """Register a task; ``call()`` must return its conversation generator."""
        if not isinstance(name, str) or not name:
            raise DriverError("task name must be a non-empty string")
        if any(existing == name for existing, _, _ in self._task_specs):
            raise DriverError(f"task {name!r} is already registered")
        if not isinstance(txn, str):
            raise DriverError("task txn must be a string")
        if not callable(call):
            raise DriverError("task call must be callable")
        self._task_specs.append((name, txn, call))

    # ------------------------------------------------------------------
    # running
    # ------------------------------------------------------------------

    def run(self) -> Run:
        """Run the registered tasks under the fair policy."""
        if self._snapshot is None:
            self._snapshot = self._runtime._snapshot()
        self._reset_run_state()
        if self._seed is not None:
            random.Random(self._seed).shuffle(self._queue)
        status = self._drive()
        return self._make_run(status)

    def replay(self, schedule: Sequence[str]) -> Run:
        """Execute recorded labels on a fresh equivalent setup.

        Raises ``DriverError`` for a label that is not currently runnable
        or a schedule that ends before the run reaches a terminal state.
        """
        if self._snapshot is None:
            self._snapshot = self._runtime._snapshot()
        else:
            self._runtime._restore(self._snapshot)
        self._reset_run_state()
        for label in schedule:
            if not isinstance(label, str):
                raise DriverError(f"schedule label must be a string, got {label!r}")
            entry = self._take_entry(label)
            self._execute_fair_entry(entry, record=True)
            if self._status_now() is not None:
                break
            if self._sched_steps >= self._budget:
                break
        status = self._status_now()
        if status is None:
            if self._sched_steps >= self._budget:
                status = RunStatus.BUDGET_EXHAUSTED
            else:
                raise DriverError(
                    "recorded schedule ended before the run reached a terminal state"
                )
        return self._make_run(status)

    # ------------------------------------------------------------------
    # run state
    # ------------------------------------------------------------------

    def _reset_run_state(self) -> None:
        self._tasks = [
            _TaskState(name, txn, call) for name, txn, call in self._task_specs
        ]
        self._tasks_by_name = {task.name: task for task in self._tasks}
        self._queue = [_TaskEntry(task.name) for task in self._tasks]
        self._pump_ids = set()
        self._pump_instances = {}
        self._pump_gens = {}
        self._pump_send = {}
        self._pump_yielded = {}
        self._pump_last_idle = {}
        self._schedule = []
        self._sched_steps = 0
        self._started = set()
        self._resolution_requested = set()
        self._stall = None
        self._deadlock = False
        self._sync_pumps()

    def _sync_pumps(self) -> None:
        objects: list[object] = []
        attached = self._runtime.attached()
        if attached is not None:
            objects.append(attached)
        objects.extend(self._runtime.detached())
        ordered = sorted(
            ((self._runtime.instance_id(obj), obj) for obj in objects),
            key=lambda pair: int(pair[0][1:]),
        )
        for iid, obj in ordered:
            if iid not in self._pump_ids:
                self._pump_ids.add(iid)
                self._pump_instances[iid] = obj
                self._pump_gens[iid] = None
                self._pump_send[iid] = _NOT_STARTED
                self._pump_yielded[iid] = False
                self._pump_last_idle[iid] = False
                self._queue.append(_PumpEntry(iid))

    # ------------------------------------------------------------------
    # scheduling
    # ------------------------------------------------------------------

    def _drive(self) -> RunStatus:
        while True:
            status = self._status_now()
            if status is not None:
                return status
            if self._sched_steps >= self._budget:
                return RunStatus.BUDGET_EXHAUSTED
            entry = self._queue.pop(0)
            self._execute_fair_entry(entry, record=True)

    def _status_now(self) -> RunStatus | None:
        if self._stall is not None:
            return RunStatus.STALL
        if self._deadlock:
            return RunStatus.DEADLOCK
        if any(isinstance(entry, _TaskEntry) for entry in self._queue):
            return None
        if any(generator is not None for generator in self._pump_gens.values()):
            return None
        if any(not idle for idle in self._pump_last_idle.values()):
            return None
        all_done = all(task.done for task in self._tasks)
        if all_done and not self._unresolved():
            return RunStatus.COMPLETED
        return RunStatus.DEADLOCK

    def _unresolved(self) -> bool:
        for txn in self._started:
            if txn in self._resolution_requested and self._runtime.decision(txn) is None:
                return True
        return False

    def _execute_fair_entry(
        self, entry: _TaskEntry | _PumpEntry, *, record: bool
    ) -> None:
        label = self._entry_label(entry)
        if record:
            self._schedule.append(label)
        if isinstance(entry, _TaskEntry):
            task = self._tasks_by_name[entry.name]
            crashed = self._task_turn(task)
            if crashed:
                self._crash_sequence()
            elif self._stall is None and not task.done and task.suspended is None:
                self._queue.append(_TaskEntry(task.name))
            return
        inst = self._pump_instances[entry.iid]
        crashed = self._pump_turn(entry.iid, inst)
        self._queue.append(entry)
        if crashed:
            self._crash_sequence()

    def _take_entry(self, label: str) -> _TaskEntry | _PumpEntry:
        for index, entry in enumerate(self._queue):
            if self._entry_label(entry) == label:
                return self._queue.pop(index)
        raise DriverError(f"label {label!r} is not runnable")

    @staticmethod
    def _entry_label(entry: _TaskEntry | _PumpEntry) -> str:
        if isinstance(entry, _TaskEntry):
            return f"task:{entry.name}"
        return f"pump:{entry.iid}"

    # ------------------------------------------------------------------
    # turns
    # ------------------------------------------------------------------

    def _task_turn(self, task: _TaskState) -> bool:
        """Execute at most one request for ``task``; return whether it crashed."""
        task.park_witness = False
        if task.done:
            return False
        if task.pending is not None:
            request = task.pending
            task.pending = None
        else:
            try:
                if task.started_gen:
                    request = task.gen.send(task.send_value)
                else:
                    request = next(task.gen)
            except StopIteration:
                task.done = True
                return False
            task.started_gen = True

        sentinels = 0
        while isinstance(request, RequestResolution):
            if request.txn not in self._started:
                self._stall = (
                    f"task:{task.name} yielded RequestResolution for a txn "
                    "whose Begin has not executed"
                )
                return False
            sentinels += 1
            if sentinels > _RESOLUTION_SENTINEL_LIMIT:
                self._stall = (
                    f"task:{task.name} yielded RequestResolution more than "
                    f"{_RESOLUTION_SENTINEL_LIMIT} times in one turn"
                )
                return False
            self._resolution_requested.add(request.txn)
            try:
                request = task.gen.send(None)
            except StopIteration:
                task.done = True
                return False

        if isinstance(request, Retry):
            if not task.park_witness:
                self._stall = (
                    f"task:{task.name} yielded Retry without a Park in the same turn"
                )
                return False
            task.send_value = None
            return False

        instance = self._runtime.attached()
        self._sched_steps += 1
        try:
            result, crashed = self._execute_request(instance, task.txn, request)
        except Exception as exc:  # boundary: convert a failed turn to a status
            self._stall = (
                f"task:{task.name} request {type(request).__name__}: {exc}"
            )
            return False
        task.send_value = result

        if isinstance(request, Park):
            task.park_witness = True
            task.suspended = request.txn
            try:
                following = task.gen.send(None)
            except StopIteration:
                task.done = True
                return crashed
            if isinstance(following, Retry):
                task.send_value = None
                return crashed
            task.pending = following
            return crashed
        return crashed

    def _pump_turn(self, iid: str, instance: object) -> bool:
        """Resume one pump invocation exactly once.

        A pump turn is one scheduler step.  The live invocation's
        generator is resumed once, sending the previous request's result;
        a yielded request executes as that step, and the entry is
        re-appended for the next turn.  A return without ever yielding a
        request is ``Idle`` (counted, no event); a return after yielding
        is ``Ok`` (counted, no event).  A fresh ``pump()`` starts only
        after the previous invocation returned.  Returns whether the turn
        crashed.
        """
        generator = self._pump_gens.get(iid)
        if generator is None:
            try:
                generator = instance.pump()
            except Exception as exc:  # boundary: convert a failed turn to a status
                self._stall = f"pump:{iid} failed: {exc}"
                return False
            self._pump_gens[iid] = generator
            self._pump_send[iid] = _NOT_STARTED
            self._pump_yielded[iid] = False
        send = self._pump_send.get(iid, _NOT_STARTED)
        try:
            request = (
                next(generator)
                if send is _NOT_STARTED
                else generator.send(send)
            )
        except StopIteration:
            yielded = self._pump_yielded.get(iid, False)
            self._pump_gens[iid] = None
            self._pump_send[iid] = _NOT_STARTED
            self._pump_yielded[iid] = False
            self._sched_steps += 1
            self._pump_last_idle[iid] = not yielded
            return False
        except Exception as exc:  # boundary: convert a failed turn to a status
            self._stall = f"pump:{iid} failed: {exc}"
            return False
        if isinstance(request, Retry):
            self._stall = f"pump:{iid} yielded Retry"
            return False
        if isinstance(request, RequestResolution):
            self._stall = f"pump:{iid} yielded RequestResolution"
            return False
        self._pump_yielded[iid] = True
        self._sched_steps += 1
        try:
            result, crashed = self._execute_request(instance, None, request)
        except Exception as exc:  # boundary: convert a failed turn to a status
            self._stall = f"pump:{iid} request {type(request).__name__}: {exc}"
            return False
        if crashed:
            self._pump_gens[iid] = None
            self._pump_send[iid] = _NOT_STARTED
            self._pump_yielded[iid] = False
            return True
        self._pump_send[iid] = result
        return False

    def _execute_request(
        self, instance: object | None, owner: str | None, request: object
    ) -> tuple[object, bool]:
        if instance is None:
            raise HarnessError("no attached instance to act for a request")
        if isinstance(request, Park):
            owner = request.txn
        self._runtime.begin_step(instance, owner=owner)
        try:
            result, crashed = self._dispatch(request)
        except BaseException:
            self._runtime._discard_step()
            raise
        self._runtime.end_step()
        self._note_pump_progress()
        return result, crashed

    def _note_pump_progress(self) -> None:
        """Mark every pump's state as changed so idle pumps are re-invoked."""
        for iid in self._pump_last_idle:
            self._pump_last_idle[iid] = False

    def _dispatch(self, request: object) -> tuple[object, bool]:
        runtime = self._runtime
        if isinstance(request, Acquire):
            return runtime.acquire(request.owner), False
        if isinstance(request, Release):
            runtime.release(request.owner)
            return None, False
        if isinstance(request, Begin):
            runtime.emit("begin", txn=request.txn, ts=request.ts)
            self._started.add(request.txn)
            return None, False
        if isinstance(request, Read):
            runtime.emit(
                "read", txn=request.txn, cell=request.cell, key=request.key
            )
            return None, False
        if isinstance(request, ReadOk):
            runtime.emit(
                "read_ok",
                txn=request.txn,
                cell=request.cell,
                key=request.key,
                value=request.value,
            )
            return None, False
        if isinstance(request, Write):
            runtime.emit(
                "write", txn=request.txn, cell=request.cell, key=request.key
            )
            return None, False
        if isinstance(request, Vote):
            runtime.emit(
                "vote",
                txn=request.txn,
                cell=request.cell,
                yes=request.yes,
            )
            return None, False
        if isinstance(request, Prepare):
            runtime.mutate(
                request.owner,
                request.cell,
                PrepareMutation(
                    request.txn,
                    request.cell,
                    request.pts,
                    tuple(request.writeset),
                ),
            )
            return None, False
        if isinstance(request, Apply):
            runtime.mutate(
                request.owner,
                request.cell,
                ApplyMutation(request.txn, request.cell),
            )
            return None, False
        if isinstance(request, Decide):
            runtime.mutate(
                request.owner,
                DECISION_LOG,
                DecideMutation(request.txn, request.decision, request.cts),
            )
            self._resolution_requested.add(request.txn)
            return None, False
        if isinstance(request, AbortCell):
            runtime.mutate(
                request.owner,
                request.cell,
                AbortMutation(request.txn),
            )
            self._resolution_requested.add(request.txn)
            return None, False
        if isinstance(request, Park):
            runtime.park(request.reason)
            return None, False
        if isinstance(request, Wake):
            runtime.wake(request.txn)
            self._wake_tasks(request.txn)
            return None, False
        if isinstance(request, Recover):
            return runtime.recover(), False
        if isinstance(request, Crash):
            runtime.crash()
            return None, True
        raise HarnessError(f"unknown request {type(request).__name__}")

    def _wake_tasks(self, txn: str) -> None:
        for task in self._tasks:
            if task.done or task.suspended != txn:
                continue
            task.suspended = None
            if not any(
                isinstance(entry, _TaskEntry) and entry.name == task.name
                for entry in self._queue
            ):
                self._queue.append(_TaskEntry(task.name))

    # ------------------------------------------------------------------
    # crash sequence
    # ------------------------------------------------------------------

    def _crash_sequence(self) -> None:
        for iid in self._pump_gens:
            self._pump_gens[iid] = None
            self._pump_send[iid] = _NOT_STARTED
            self._pump_yielded[iid] = False
            self._pump_last_idle[iid] = False
        self._sync_pumps()
        if self._recover_continuation():
            return
        if self._stall is not None or self._deadlock:
            return
        self._queue = [
            entry for entry in self._queue if not isinstance(entry, _TaskEntry)
        ]
        for task in self._tasks:
            if task.done:
                continue
            self._queue = [
                entry
                for entry in self._queue
                if not (
                    isinstance(entry, _TaskEntry) and entry.name == task.name
                )
            ]
            task.suspended = None
            task.park_witness = False
            crashed = self._task_turn(task)
            if crashed:
                self._crash_sequence()
                return
            elif not task.done and task.suspended is None:
                self._queue.append(_TaskEntry(task.name))

    def _recover_continuation(self) -> bool:
        """Drive recovery; return whether it triggered a nested crash sequence."""
        instance = self._runtime.attached()
        if instance is None:
            return False
        try:
            generator = instance.recover()
        except Exception as exc:  # boundary: convert a failed turn to a status
            self._stall = f"recovery continuation failed: {exc}"
            return False
        send: object = _NOT_STARTED
        while True:
            try:
                request = (
                    next(generator)
                    if send is _NOT_STARTED
                    else generator.send(send)
                )
            except StopIteration:
                return False
            except Exception as exc:  # boundary: convert a failed turn to a status
                self._stall = f"recovery continuation failed: {exc}"
                return False
            send = None
            self._sched_steps += 1
            if isinstance(request, Retry):
                self._stall = "recovery continuation yielded Retry"
                return False
            acting = self._runtime.attached()
            try:
                result, crashed = self._execute_request(acting, None, request)
            except Exception as exc:  # boundary: convert a failed turn to a status
                self._stall = (
                    f"recovery request {type(request).__name__}: {exc}"
                )
                return False
            if isinstance(request, Park):
                self._deadlock = True
                return False
            if crashed:
                self._crash_sequence()
                return True
            send = result

    # ------------------------------------------------------------------
    # result
    # ------------------------------------------------------------------

    def _make_run(self, status: RunStatus) -> Run:
        error = self._stall if status is RunStatus.STALL else None
        return Run(
            trace=self._runtime.trace_events(),
            schedule=tuple(self._schedule),
            steps=self._sched_steps,
            status=status,
            window=self._window,
            error=error,
        )
