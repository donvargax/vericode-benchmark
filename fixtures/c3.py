"""C3: single-slot parked contender.

``T2`` takes the only slot, observes an unresolved prepared write, and parks
after releasing the slot.  The prepared coordinator then acquires, records
the decision, applies, and wakes the contender, which re-acquires and
resolves.  The tape must complete under the bound, with no park while a slot
is held.
"""

from __future__ import annotations

from harness.driver import (
    Acquire,
    Apply,
    Begin,
    Decide,
    Park,
    Prepare,
    Read,
    ReadOk,
    Release,
    RequestResolution,
    Retry,
    RunStatus,
    Wake,
    Write,
)

from . import checks
from .checks import OBSERVATION, TRIGGER, Expectation, Expected
from .tape import Tape, TaskSpec


def _coordinator():
    yield Begin("T1", 1)
    yield RequestResolution("T1")
    yield Acquire("T1")
    yield Prepare("T1", "T1", "c0", 2, (("k", "a"),))
    yield Release("T1")
    yield Wake("T2")
    yield Park("T1", "await-contender")
    yield Retry()

    yield Acquire("T1")
    yield Decide("T1", "T1", "commit", 5)
    yield Apply("T1", "T1", "c0")
    yield Release("T1")
    yield Wake("T2")


def _contender():
    yield Begin("T2", 10)
    yield Park("T2", "await-prepare")
    yield Retry()

    yield Acquire("T2")
    yield Write("T2", "c0", "k")
    yield Read("T2", "c0", "k")
    yield Release("T2")
    yield Wake("T1")
    yield Park("T2", "prepared-barrier")
    yield Retry()

    yield Acquire("T2")
    yield ReadOk("T2", "c0", "k", "a")
    yield Prepare("T2", "T2", "c0", 11, (("k", "b"),))
    yield Decide("T2", "T2", "commit", 12)
    yield Apply("T2", "T2", "c0")
    yield Release("T2")


def _trigger(view) -> bool:
    events = view.run.trace
    park = checks.find_index(events, "park", txn="T2", reason="prepared-barrier")
    if park is None:
        return False
    acquires_t2 = checks.indices(events, "acquire", owner="T2", ok=True)
    releases_t2 = checks.indices(events, "release", owner="T2")
    acquires_t1 = checks.indices(events, "acquire", owner="T1", ok=True)
    decide_t1 = checks.indices(events, "decide", txn="T1")
    wakes_t2 = checks.indices(events, "wake", txn="T2")
    wakes_after_decision = tuple(
        index
        for index in wakes_t2
        if any(index > decided for decided in decide_t1)
    )
    return (
        any(index < park for index in acquires_t2)
        and any(index < park for index in releases_t2)
        and any(
            acquire > release
            for acquire in acquires_t1
            for release in releases_t2
        )
        and any(index > park for index in decide_t1)
        and bool(wakes_after_decision)
        and any(
            acquire > wake
            for acquire in acquires_t2
            for wake in wakes_after_decision
        )
        and len(decide_t1) == 1
        and checks.count(events, "decide", txn="T2") == 1
        and view.run.steps <= 2000
    )


def _resolved_state(view) -> bool:
    first = checks.decision(view, "T1")
    second = checks.decision(view, "T2")
    return (
        first is not None
        and first.decision == "commit"
        and first.commit_ts == 5
        and second is not None
        and second.decision == "commit"
        and second.commit_ts == 12
        and checks.versions(view, "c0", "k") == ((5, "a"), (12, "b"))
    )


def _no_park_while_holding(view) -> bool:
    return not checks.parked_with_slot(view)


def _read_barrier_held(view) -> bool:
    events = view.run.trace
    failed_read = checks.find_index(events, "read", txn="T2", cell="c0", key="k")
    decide_t1 = checks.find_index(events, "decide", txn="T1")
    if failed_read is None or decide_t1 is None or failed_read > decide_t1:
        return False
    reads_ok = checks.indices(events, "read_ok", txn="T2")
    return len(reads_ok) == 1 and reads_ok[0] > decide_t1


TAPE = Tape(
    id="C3",
    summary="Single-slot parked contender resolved after a prepared coordinator",
    cells=("c0",),
    keys=("k",),
    slots=1,
    seed=0,
    window=8,
    budget=2000,
    tasks=(
        TaskSpec("coordinator", "T1", _coordinator),
        TaskSpec("contender", "T2", _contender),
    ),
)

EXPECTED = Expected(
    id="C3",
    status=RunStatus.COMPLETED,
    max_steps=2000,
    window=8,
    expectations=(
        Expectation(
            "park after release and coordinator resolution",
            TRIGGER,
            _trigger,
            "T2 parks after releasing its slot, T1 acquires and decides after "
            "the park, and T2 re-acquires after the wake",
        ),
        Expectation(
            "both decisions and versions",
            OBSERVATION,
            _resolved_state,
            "T1 commits at 5 and T2 at 12 and c0 carries both versions once",
        ),
        Expectation(
            "no park while holding a slot",
            OBSERVATION,
            _no_park_while_holding,
            "no transaction parks while its owner still holds a lease slot",
        ),
        Expectation(
            "prepared barrier before the decision",
            OBSERVATION,
            _read_barrier_held,
            "T2's attempted read yields no value until T1's durable decision",
        ),
    ),
)
