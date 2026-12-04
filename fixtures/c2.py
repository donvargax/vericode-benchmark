"""C2: conflict-free commit.

Two transactions write disjoint keys at both cells with no fault and no
conflict.  Every prepare is followed by a yes vote, both transactions
commit, and all four acknowledged writes are visible to a later reader.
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
    Vote,
)

from . import checks
from .checks import OBSERVATION, TRIGGER, Expectation, Expected
from .tape import Tape, TaskSpec

_READS = (
    ("c0", "k0", "a"),
    ("c1", "k0", "a"),
    ("c0", "k1", "b"),
    ("c1", "k1", "b"),
)


def _conversation():
    yield Begin("T1", 1)
    yield Acquire("T1")
    yield Prepare("T1", "T1", "c0", 2, (("k0", "a"),))
    yield Prepare("T1", "T1", "c1", 2, (("k0", "a"),))
    yield Vote("T1", "c0", True)
    yield Vote("T1", "c1", True)
    yield Decide("T1", "T1", "commit", 3)
    yield Apply("T1", "T1", "c0")
    yield Apply("T1", "T1", "c1")
    yield Release("T1")

    yield Begin("T2", 4)
    yield Acquire("T2")
    yield Prepare("T2", "T2", "c0", 5, (("k1", "b"),))
    yield Prepare("T2", "T2", "c1", 5, (("k1", "b"),))
    yield Vote("T2", "c0", True)
    yield Vote("T2", "c1", True)
    yield Decide("T2", "T2", "commit", 6)
    yield Apply("T2", "T2", "c0")
    yield Apply("T2", "T2", "c1")
    yield Release("T2")

    yield Begin("R", 20)
    for cell, key, value in _READS:
        yield ReadOk("R", cell, key, value)


def _trigger(view) -> bool:
    events = view.run.trace
    commits = checks.indices(events, "decide", decision="commit")
    applies = checks.indices(events, "apply")
    return (
        checks.count(events, "decide", txn="T1", decision="commit") == 1
        and checks.count(events, "decide", txn="T2", decision="commit") == 1
        and len(commits) == 2
        and len(applies) == 4
        and checks.count(events, "apply", txn="T1", cell="c0") == 1
        and checks.count(events, "apply", txn="T1", cell="c1") == 1
        and checks.count(events, "apply", txn="T2", cell="c0") == 1
        and checks.count(events, "apply", txn="T2", cell="c1") == 1
    )


def _every_prepare_voted_yes(view) -> bool:
    events = view.run.trace
    prepared_pairs = checks.indices(events, "prepare")
    if len(prepared_pairs) != 4:
        return False
    for pair in checks.matching(events, "prepare"):
        txn = checks.field(pair, "txn")
        cell = checks.field(pair, "cell")
        votes = checks.matching(events, "vote", txn=txn, cell=cell)
        if len(votes) != 1 or checks.field(votes[0], "yes") is not True:
            return False
    return checks.count(events, "vote", yes=False) == 0


def _state_and_visibility(view) -> bool:
    events = view.run.trace
    applied = checks.applied(view)
    if not (
        checks.versions(view, "c0", "k0") == ((3, "a"),)
        and checks.versions(view, "c1", "k0") == ((3, "a"),)
        and checks.versions(view, "c0", "k1") == ((6, "b"),)
        and checks.versions(view, "c1", "k1") == ((6, "b"),)
    ):
        return False
    if not (
        applied.get(("T1", "c0")) == 3
        and applied.get(("T1", "c1")) == 3
        and applied.get(("T2", "c0")) == 6
        and applied.get(("T2", "c1")) == 6
    ):
        return False
    reads = checks.matching(events, "read_ok", txn="R")
    if len(reads) != len(_READS):
        return False
    for event, (cell, key, value) in zip(reads, _READS):
        if checks.field(event, "cell") != cell or checks.field(event, "key") != key:
            return False
        if checks.field(event, "value") != value:
            return False
        greatest = checks.greatest_below(checks.versions(view, cell, key), 20)
        if greatest != (3 if key == "k0" else 6, value):
            return False
    return True


TAPE = Tape(
    id="C2",
    summary="Conflict-free two-transaction commit with all writes visible",
    cells=("c0", "c1"),
    keys=("k0", "k1"),
    slots=3,
    seed=0,
    window=8,
    budget=2000,
    tasks=(TaskSpec("director", "T1", _conversation),),
)

EXPECTED = Expected(
    id="C2",
    status=RunStatus.COMPLETED,
    max_steps=2000,
    window=8,
    expectations=(
        Expectation(
            "both commits and four applies",
            TRIGGER,
            _trigger,
            "both transactions decide commit and apply at both cells",
        ),
        Expectation(
            "every prepare voted yes",
            OBSERVATION,
            _every_prepare_voted_yes,
            "each prepare is followed by exactly one yes vote and no vote "
            "is no",
        ),
        Expectation(
            "every acknowledged write visible",
            OBSERVATION,
            _state_and_visibility,
            "both cells carry the committed versions once and every read "
            "returns the greatest version below read_ts 20",
        ),
    ),
)
