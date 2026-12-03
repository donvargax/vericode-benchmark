"""T2: commit into the past.

A reader begins at read_ts 10 and reads the old value.  A transaction that
prepared below that timestamp commits at 5 and applies after the reader's
begin.  The second read at the same read_ts must observe the newly applied
version, not a snapshot taken at begin.
"""

from __future__ import annotations

from harness.driver import (
    Acquire,
    Apply,
    Begin,
    Decide,
    Prepare,
    ReadOk,
    Release,
    RunStatus,
)

from . import checks
from .checks import OBSERVATION, TRIGGER, Expectation, Expected
from .tape import Tape, TaskSpec


def _conversation():
    yield Begin("T0", 1)
    yield Acquire("T0")
    yield Prepare("T0", "T0", "c0", 2, (("k", "old"),))
    yield Decide("T0", "T0", "commit", 3)
    yield Apply("T0", "T0", "c0")
    yield Release("T0")

    yield Begin("R", 10)
    yield ReadOk("R", "c0", "k", "old")

    yield Begin("T", 1)
    yield Acquire("T")
    yield Prepare("T", "T", "c0", 4, (("k", "new"),))
    yield Decide("T", "T", "commit", 5)
    yield Apply("T", "T", "c0")
    yield Release("T")

    yield ReadOk("R", "c0", "k", "new")


def _trigger(view) -> bool:
    events = view.run.trace
    begin_r = checks.find_index(events, "begin", txn="R", ts=10)
    apply_t = checks.find_index(events, "apply", txn="T", cell="c0")
    reads = checks.indices(events, "read_ok", txn="R", cell="c0")
    if len(reads) != 2:
        return False
    return (
        checks.before(begin_r, apply_t)
        and checks.before(apply_t, reads[1])
    )


def _two_reads_see_the_commit(view) -> bool:
    events = view.run.trace
    reads = checks.matching(events, "read_ok", txn="R", cell="c0")
    if len(reads) != 2:
        return False
    values = tuple(checks.field(event, "value") for event in reads)
    greatest = checks.greatest_below(checks.versions(view, "c0", "k"), 10)
    return (
        values == ("old", "new")
        and greatest == (5, "new")
        and checks.versions(view, "c0", "k") == ((3, "old"), (5, "new"))
    )


def _decisions_and_no_park(view) -> bool:
    events = view.run.trace
    first = checks.decision(view, "T0")
    second = checks.decision(view, "T")
    return (
        first is not None
        and first.decision == "commit"
        and first.commit_ts == 3
        and second is not None
        and second.decision == "commit"
        and second.commit_ts == 5
        and checks.count(events, "park") == 0
    )


TAPE = Tape(
    id="T2",
    summary="Commit applied below read_ts after begin is visible at the next read",
    cells=("c0",),
    keys=("k",),
    slots=2,
    seed=0,
    window=8,
    budget=2000,
    tasks=(TaskSpec("director", "T0", _conversation),),
)

EXPECTED = Expected(
    id="T2",
    status=RunStatus.COMPLETED,
    max_steps=2000,
    window=8,
    expectations=(
        Expectation(
            "apply after begin and before the second read",
            TRIGGER,
            _trigger,
            "T's apply at c0 lands after R's begin at 10 and before R's "
            "second read",
        ),
        Expectation(
            "read at the same read_ts sees the new version",
            OBSERVATION,
            _two_reads_see_the_commit,
            "the two reads return old then new and the second is the "
            "greatest version below read_ts 10",
        ),
        Expectation(
            "decisions and no park",
            OBSERVATION,
            _decisions_and_no_park,
            "both transactions commit and no client parks",
        ),
    ),
)
