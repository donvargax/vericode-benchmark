"""T3: prepared-write barrier.

A prepared write below the reader's read_ts blocks a value: the read emits
``read`` without a value and the reader parks.  After the coordinator's
durable decision the barrier lifts and the reader sees the committed value.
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
    Retry,
    RunStatus,
    Wake,
)

from . import checks
from .checks import OBSERVATION, TRIGGER, Expectation, Expected
from .tape import Tape, TaskSpec


def _coordinator():
    yield Begin("T", 1)
    yield Acquire("T")
    yield Prepare("T", "T", "c0", 2, (("k", "new"),))
    yield Release("T")
    yield Wake("R")
    yield Park("T", "await-reader")
    yield Retry()

    yield Acquire("T")
    yield Decide("T", "T", "commit", 5)
    yield Apply("T", "T", "c0")
    yield Wake("R")
    yield Release("T")


def _reader():
    yield Begin("R", 10)
    yield Park("R", "await-prepare")
    yield Retry()

    yield Read("R", "c0", "k")
    yield Wake("T")
    yield Park("R", "prepared-barrier")
    yield Retry()

    yield ReadOk("R", "c0", "k", "new")


def _trigger(view) -> bool:
    events = view.run.trace
    prepare_t = checks.find_index(events, "prepare", txn="T", cell="c0")
    read_r = checks.find_index(events, "read", txn="R", cell="c0", key="k")
    decide_t = checks.find_index(events, "decide", txn="T")
    park_r = checks.find_index(events, "park", txn="R", reason="prepared-barrier")
    read_ok = checks.indices(events, "read_ok", txn="R")
    wakes_r = checks.indices(events, "wake", txn="R")
    if decide_t is None:
        return False
    return (
        checks.before(prepare_t, read_r)
        and checks.before(read_r, decide_t)
        and checks.before(read_r, park_r)
        and not any(index < decide_t for index in read_ok)
        and any(
            index > wake
            for index in read_ok
            for wake in wakes_r
            if wake > decide_t
        )
    )


def _state(view) -> bool:
    record = checks.decision(view, "T")
    return (
        record is not None
        and record.decision == "commit"
        and record.commit_ts == 5
        and checks.versions(view, "c0", "k") == ((5, "new"),)
    )


def _no_park_while_holding(view) -> bool:
    return not checks.parked_with_slot(view)


TAPE = Tape(
    id="T3",
    summary="Unresolved prepared write blocks a read until the durable decision",
    cells=("c0",),
    keys=("k",),
    slots=1,
    seed=0,
    window=8,
    budget=2000,
    tasks=(
        TaskSpec("coordinator", "T", _coordinator),
        TaskSpec("reader", "R", _reader),
    ),
)

EXPECTED = Expected(
    id="T3",
    status=RunStatus.COMPLETED,
    max_steps=2000,
    window=8,
    expectations=(
        Expectation(
            "read and barrier park before the decision",
            TRIGGER,
            _trigger,
            "R's attempted read and prepared-barrier park occur after the "
            "prepare and before the durable decision",
        ),
        Expectation(
            "no value before resolution and one version after",
            OBSERVATION,
            _state,
            "T commits at 5 and c0 carries exactly one new version",
        ),
        Expectation(
            "no park while holding a slot",
            OBSERVATION,
            _no_park_while_holding,
            "no transaction parks while its owner still holds a lease slot",
        ),
    ),
)
