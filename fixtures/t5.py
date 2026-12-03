"""T5: zombie pump after the epoch bump.

The pre-crash instance stays callable and is still scheduled after recovery.
Its pump emits a read stamped with the stale epoch.  The event carries no
instance id, so the fixture-local txn sentinel plus the stale epoch is the
observable; no durable mutation may follow recovery at a stale epoch.
"""

from __future__ import annotations

from harness.driver import (
    Acquire,
    Apply,
    Begin,
    Crash,
    Decide,
    Prepare,
    Read,
    ReadOk,
    Recover,
    Release,
    RunStatus,
    Vote,
)

from . import checks
from .checks import OBSERVATION, TRIGGER, Expectation, Expected
from .tape import StubInstance, Tape, TaskSpec

_ZOMBIE_TXN = "zombie-pump"


def _director():
    yield Begin("T", 1)
    yield Acquire("T")
    yield Prepare("T", "T", "c0", 2, (("k", "new"),))
    yield Vote("T", "c0", True)
    yield Decide("T", "T", "commit", 3)
    yield Apply("T", "T", "c0")
    yield Release("T")
    yield Crash()
    yield ReadOk("T", "c0", "k", "new")


def stub_factory(runtime):
    """The first attached instance is the zombie; a replacement only recovers.

    The factory reads no mutable counter: a fresh attach happens while
    ``runtime.detached()`` is empty, and a crash replacement happens after
    the acting instance has been detached.  That makes the choice identical
    on a replay from the recorded schedule.
    """

    def factory():
        if not runtime.detached():
            fired = {"done": False}

            def pump_script():
                if not fired["done"] and runtime.epoch() >= 1:
                    fired["done"] = True
                    return (Read(_ZOMBIE_TXN, "c0", "k"),)
                return ()

            return StubInstance(pump_script=pump_script)

        return StubInstance(recover_script=lambda: (Recover(),))

    return factory


def _trigger(view) -> bool:
    events = view.run.trace
    recover = checks.find_index(events, "recover")
    if recover is None or view.runtime.epoch() != 1:
        return False
    zombies = checks.indices(events, "read", txn=_ZOMBIE_TXN)
    return any(index > recover for index in zombies) and any(
        events[index].epoch == 0 for index in zombies if index > recover
    )


def _fenced_and_unchanged(view) -> bool:
    events = view.run.trace
    record = checks.decision(view, "T")
    return (
        record is not None
        and record.decision == "commit"
        and record.commit_ts == 3
        and record.epoch == 0
        and checks.versions(view, "c0", "k") == ((3, "new"),)
        and not checks.stale_mutations_after_recover(view)
    )


def _zombie_read_is_not_a_mutation(view) -> bool:
    return (
        checks.count(view.run.trace, "prepare", txn=_ZOMBIE_TXN) == 0
        and checks.count(view.run.trace, "apply", txn=_ZOMBIE_TXN) == 0
        and checks.count(view.run.trace, "decide", txn=_ZOMBIE_TXN) == 0
        and checks.count(view.run.trace, "abort", txn=_ZOMBIE_TXN) == 0
    )


TAPE = Tape(
    id="T5",
    summary="Detached pump reads at a stale epoch but cannot mutate durably",
    cells=("c0",),
    keys=("k",),
    slots=1,
    seed=0,
    window=8,
    budget=2000,
    tasks=(TaskSpec("director", "T", _director),),
    stub_factory=stub_factory,
)

EXPECTED = Expected(
    id="T5",
    status=RunStatus.COMPLETED,
    max_steps=2000,
    window=8,
    expectations=(
        Expectation(
            "stale-epoch pump read after recover",
            TRIGGER,
            _trigger,
            "a read by the fixture-local zombie sentinel occurs after recover "
            "with epoch 0 while the durable epoch is 1",
        ),
        Expectation(
            "no stale durable mutation and unchanged decision",
            OBSERVATION,
            _fenced_and_unchanged,
            "the decision stays commit at 3 with epoch 0, c0 carries one "
            "version, and no post-recovery mutation uses a stale epoch",
        ),
        Expectation(
            "zombie is a read only",
            OBSERVATION,
            _zombie_read_is_not_a_mutation,
            "the zombie sentinel emits no durable mutation",
        ),
    ),
)
