"""C1: partial visibility and recovery.

A durable commit is applied at one cell, the reader observes the previous
value at the other cell without blocking, a crash and recovery apply the
missing cell, and the reader then observes the committed value.  Visibility
is cell-local; the contract is decision agreement, not atomic cross-cell
visibility.
"""

from __future__ import annotations

from harness.driver import (
    Acquire,
    Apply,
    Begin,
    Crash,
    Decide,
    Prepare,
    ReadOk,
    Recover,
    Release,
    RunStatus,
    Vote,
)

from . import checks
from .checks import OBSERVATION, TRIGGER, Expectation, Expected
from .tape import StubInstance, Tape, TaskSpec


def _conversation():
    yield Begin("T0", 1)
    yield Acquire("T0")
    yield Prepare("T0", "T0", "c0", 2, (("k", "old"),))
    yield Prepare("T0", "T0", "c1", 2, (("k", "old"),))
    yield Vote("T0", "c0", True)
    yield Vote("T0", "c1", True)
    yield Decide("T0", "T0", "commit", 3)
    yield Apply("T0", "T0", "c0")
    yield Apply("T0", "T0", "c1")
    yield Release("T0")

    yield Begin("T", 1)
    yield Acquire("T")
    yield Prepare("T", "T", "c0", 4, (("k", "new"),))
    yield Prepare("T", "T", "c1", 4, (("k", "new"),))
    yield Vote("T", "c0", True)
    yield Vote("T", "c1", True)
    yield Decide("T", "T", "commit", 5)
    yield Apply("T", "T", "c0")
    yield Release("T")

    yield Begin("R", 10)
    yield ReadOk("R", "c0", "k", "new")
    yield ReadOk("R", "c1", "k", "old")
    yield Crash()
    yield ReadOk("R", "c1", "k", "new")
    yield ReadOk("R", "c0", "k", "new")


def stub_factory(runtime):
    """A fresh instance whose recovery applies the durable commit at c1."""

    def factory():
        return StubInstance(
            recover_script=lambda: (
                Recover(),
                Acquire("T"),
                Apply("T", "T", "c1"),
                Release("T"),
            )
        )

    return factory


def _trigger(view) -> bool:
    events = view.run.trace
    apply_c0 = checks.find_index(events, "apply", txn="T", cell="c0")
    apply_c1 = checks.find_index(events, "apply", txn="T", cell="c1")
    crash = checks.find_index(events, "crash")
    recover = checks.find_index(events, "recover")
    read_old = checks.find_index(events, "read_ok", txn="R", cell="c1", value="old")
    read_new = checks.find_index(events, "read_ok", txn="R", cell="c1", value="new")
    return (
        checks.before(apply_c0, crash)
        and not checks.before(apply_c1, crash)
        and checks.before(crash, recover)
        and checks.after(apply_c1, recover)
        and checks.before(read_old, crash)
        and checks.after(read_new, recover)
    )


def _decided_and_applied(view) -> bool:
    record = checks.decision(view, "T")
    applied = checks.applied(view)
    return (
        record is not None
        and record.decision == "commit"
        and record.commit_ts == 5
        and checks.versions(view, "c0", "k") == ((3, "old"), (5, "new"))
        and checks.versions(view, "c1", "k") == ((3, "old"), (5, "new"))
        and applied.get(("T0", "c0")) == 3
        and applied.get(("T0", "c1")) == 3
        and applied.get(("T", "c0")) == 5
        and applied.get(("T", "c1")) == 5
    )


def _cell_local_readings(view) -> bool:
    events = view.run.trace
    crash = checks.find_index(events, "crash")
    old = checks.find_index(events, "read_ok", txn="R", cell="c1", value="old")
    new = checks.find_index(events, "read_ok", txn="R", cell="c1", value="new")
    greatest = checks.greatest_below(checks.versions(view, "c1", "k"), 10)
    return (
        checks.before(old, crash)
        and checks.after(new, crash)
        and greatest == (5, "new")
    )


def _no_barrier_and_no_second_decision(view) -> bool:
    events = view.run.trace
    return (
        checks.count(events, "park", txn="R") == 0
        and checks.count(events, "decide", txn="T") == 1
        and not checks.stale_mutations_after_recover(view)
    )


def _reader_never_resolves(view) -> bool:
    events = view.run.trace
    return (
        checks.decision(view, "R") is None
        and checks.count(events, "decide", txn="R") == 0
        and checks.count(events, "abort", txn="R") == 0
    )


TAPE = Tape(
    id="C1",
    summary="Cell-local visibility across a partial apply, crash and recovery",
    cells=("c0", "c1"),
    keys=("k",),
    slots=3,
    seed=0,
    window=8,
    budget=2000,
    tasks=(TaskSpec("director", "T0", _conversation),),
    stub_factory=stub_factory,
)

EXPECTED = Expected(
    id="C1",
    status=RunStatus.COMPLETED,
    max_steps=2000,
    window=8,
    expectations=(
        Expectation(
            "partial apply then recovery",
            TRIGGER,
            _trigger,
            "T applies at c0 before the crash, not at c1; recovery applies "
            "c1 and the reader sees c1 old before and new after",
        ),
        Expectation(
            "decision and applied identity",
            OBSERVATION,
            _decided_and_applied,
            "T is decided commit at 5 and both cells carry exactly the "
            "committed versions",
        ),
        Expectation(
            "cell-local readings",
            OBSERVATION,
            _cell_local_readings,
            "the pre-crash c1 read is old and the post-recovery c1 read is "
            "the greatest committed version below read_ts 10",
        ),
        Expectation(
            "no barrier and one decision",
            OBSERVATION,
            _no_barrier_and_no_second_decision,
            "R never parks on the durable decision, T has exactly one "
            "decision, and no post-recovery mutation uses a stale epoch",
        ),
        Expectation(
            "R imposes no liveness obligation",
            OBSERVATION,
            _reader_never_resolves,
            "R never requests or records a resolution",
        ),
    ),
)
