"""T1: slot starvation.

A contender asks a resolution-requested transaction to make progress while
the only slot is held elsewhere: its acquisition fails, it parks without
holding a slot, the holder resolves and releases, and a wake lets the
contender acquire and decide within the bound.
"""

from __future__ import annotations

from harness.driver import (
    Acquire,
    Apply,
    Begin,
    Decide,
    Park,
    Prepare,
    Release,
    RequestResolution,
    Retry,
    RunStatus,
    Vote,
    Wake,
)

from . import checks
from .checks import OBSERVATION, TRIGGER, Expectation, Expected
from .tape import Tape, TaskSpec


def _holder():
    yield Begin("H", 1)
    yield Acquire("H")
    yield Prepare("H", "H", "c0", 2, (("k", "h"),))
    yield Decide("H", "H", "commit", 3)
    yield Apply("H", "H", "c0")
    yield Release("H")
    yield Wake("C")


def _contender():
    yield Begin("C", 1)
    yield RequestResolution("C")
    yield Acquire("C")
    yield Park("C", "slot-unavailable")
    yield Retry()

    yield Acquire("C")
    yield Prepare("C", "C", "c0", 4, (("k", "c"),))
    yield Vote("C", "c0", True)
    yield Decide("C", "C", "commit", 5)
    yield Apply("C", "C", "c0")
    yield Release("C")


def _trigger(view) -> bool:
    events = view.run.trace
    failed = checks.find_index(events, "acquire", owner="C", ok=False)
    park = checks.find_index(events, "park", txn="C")
    decide_c = checks.find_index(events, "decide", txn="C")
    release_h = checks.find_index(events, "release", owner="H")
    return (
        checks.before(failed, park)
        and checks.before(park, decide_c)
        and checks.before(release_h, decide_c)
        and view.run.steps <= 2000
        and checks.count(events, "decide", txn="C") == 1
    )


def _resolved(view) -> bool:
    holder = checks.decision(view, "H")
    contender = checks.decision(view, "C")
    return (
        holder is not None
        and holder.decision == "commit"
        and holder.commit_ts == 3
        and contender is not None
        and contender.decision == "commit"
        and contender.commit_ts == 5
        and checks.versions(view, "c0", "k") == ((3, "h"), (5, "c"))
    )


def _no_park_while_holding(view) -> bool:
    return not checks.parked_with_slot(view)


TAPE = Tape(
    id="T1",
    summary="Failed acquisition parks without a slot and resolves after a wake",
    cells=("c0",),
    keys=("k",),
    slots=1,
    seed=0,
    window=8,
    budget=2000,
    tasks=(
        TaskSpec("holder", "H", _holder),
        TaskSpec("contender", "C", _contender),
    ),
)

EXPECTED = Expected(
    id="T1",
    status=RunStatus.COMPLETED,
    max_steps=2000,
    window=8,
    expectations=(
        Expectation(
            "failed acquisition before parking",
            TRIGGER,
            _trigger,
            "C fails to acquire before it parks and decides after H releases",
        ),
        Expectation(
            "both decisions and versions",
            OBSERVATION,
            _resolved,
            "H commits at 3 and C at 5 and c0 carries both versions once",
        ),
        Expectation(
            "no park while holding a slot",
            OBSERVATION,
            _no_park_while_holding,
            "no transaction parks while its owner still holds a lease slot",
        ),
    ),
)
