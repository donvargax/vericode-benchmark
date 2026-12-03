"""T4: crash after the first apply.

A committed transaction applies at one cell, the instance crashes, and
recovery completes the second cell exactly once.  The durable decision,
including its pre-bump epoch and commit timestamp, is unchanged.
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
    yield Begin("T", 1)
    yield Acquire("T")
    yield Prepare("T", "T", "c0", 2, (("k", "new"),))
    yield Prepare("T", "T", "c1", 2, (("k", "new"),))
    yield Vote("T", "c0", True)
    yield Vote("T", "c1", True)
    yield Decide("T", "T", "commit", 5)
    yield Apply("T", "T", "c0")
    yield Release("T")
    yield Crash()
    yield ReadOk("T", "c0", "k", "new")
    yield ReadOk("T", "c1", "k", "new")


def stub_factory(runtime):
    """A fresh instance whose recovery applies the missing cell."""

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
    crash = checks.find_index(events, "crash")
    recover = checks.find_index(events, "recover")
    applies_before = checks.indices(events, "apply", txn="T")
    before_crash = tuple(
        index for index in applies_before if crash is not None and index < crash
    )
    apply_c1 = checks.find_index(events, "apply", txn="T", cell="c1")
    return (
        len(before_crash) == 1
        and checks.before(crash, recover)
        and checks.before(recover, apply_c1)
        and checks.count(events, "decide", txn="T") == 1
    )


def _applied_once(view) -> bool:
    applied = checks.applied(view)
    return (
        applied.get(("T", "c0")) == 5
        and applied.get(("T", "c1")) == 5
        and checks.versions(view, "c0", "k") == ((5, "new"),)
        and checks.versions(view, "c1", "k") == ((5, "new"),)
    )


def _decision_unchanged(view) -> bool:
    record = checks.decision(view, "T")
    events = view.run.trace
    return (
        record is not None
        and record.decision == "commit"
        and record.commit_ts == 5
        and record.epoch == 0
        and checks.count(events, "decide", txn="T") == 1
        and not checks.stale_mutations_after_recover(view)
    )


TAPE = Tape(
    id="T4",
    summary="Crash after the first apply, recovery completes the second exactly once",
    cells=("c0", "c1"),
    keys=("k",),
    slots=2,
    seed=0,
    window=8,
    budget=2000,
    tasks=(TaskSpec("director", "T", _conversation),),
    stub_factory=stub_factory,
)

EXPECTED = Expected(
    id="T4",
    status=RunStatus.COMPLETED,
    max_steps=2000,
    window=8,
    expectations=(
        Expectation(
            "one apply before crash and the second after recovery",
            TRIGGER,
            _trigger,
            "exactly one apply precedes the crash, recovery follows it, and "
            "the c1 apply follows recovery",
        ),
        Expectation(
            "both cells applied exactly once",
            OBSERVATION,
            _applied_once,
            "the applied map and both cells carry T's commit at 5 once",
        ),
        Expectation(
            "decision unchanged across the epoch bump",
            OBSERVATION,
            _decision_unchanged,
            "the decision stays commit at 5 with epoch 0 and no post-recovery "
            "mutation uses a stale epoch",
        ),
    ),
)
