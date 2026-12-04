"""Shared scenes and reference-driven conversations for the reference contracts.

A scenario builds a *reference tape* from a frozen fixture template with
``dataclasses.replace(template, tasks=<reference conversations>,
stub_factory=<factory>)``.  The template contributes the cells, keys, slot
count, seed, fairness window and step budget; the conversations replay each
fixture's workload through the reference's published client shape and its
protocol surface.

``reference.impl`` is imported lazily, when a tape starts, so that importing
this module (and collecting the scenarios) never requires the implementation
to exist yet.  Nothing here reads a clock, the environment, the network, the
filesystem, or unseeded randomness: the frozen ``Tape.run`` drives the fair
driver with ``seed=None`` in registration order.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Generator
from typing import TYPE_CHECKING

from fixtures.tape import StubInstance, Tape, TaskSpec
from harness.driver import Crash, Read, Wake

if TYPE_CHECKING:
    from harness.runtime import Runtime

_REFERENCE = None
_ZOMBIE_CLASS = None


def reference():
    """The lazily imported ``reference.impl`` module."""
    global _REFERENCE
    if _REFERENCE is None:
        import reference.impl as module

        _REFERENCE = module
    return _REFERENCE


def reference_instance_factory(runtime: "Runtime"):
    """A ``stub_factory`` returning the reference's own instance factory."""
    return reference().instance_factory(runtime)


def t5_composite_factory(runtime: "Runtime"):
    """First attach is the fixture's zombie stub; the crash replacement is the reference.

    The zombie read is timed by ``runtime.epoch() >= 1`` and the ``fired``
    guard is rebuilt for every attach, so a replay from the recorded schedule
    sees a fresh stub exactly as the frozen tape does.
    """

    def factory():
        if not runtime.detached():
            fired = {"done": False}

            def pump_script():
                if not fired["done"] and runtime.epoch() >= 1:
                    fired["done"] = True
                    return (Read("zombie-pump", "c0", "k"),)
                return ()

            return StubInstance(pump_script=pump_script)
        return reference().ReferenceInstance(runtime)

    return factory


def zombie_instance(runtime: "Runtime"):
    """A stale-epoch reference instance used as a fault wrapper.

    The first ``pump`` invocation at a stale epoch emits the fixture-local
    stale read, then attempts a ``prepare`` whose mutation is the fence's
    subject.  Later invocations attempt only the mutation, so the pump settles
    back to ``Idle``.
    """
    global _ZOMBIE_CLASS
    if _ZOMBIE_CLASS is None:
        module = reference()

        class ZombieInstance(module.ReferenceInstance):
            def __init__(self, runtime: "Runtime") -> None:
                super().__init__(runtime)
                self._zombie_read_sent = False

            def pump(self) -> Generator[object, object, object]:
                stale = self.epoch != self.runtime.epoch()
                if stale and not self._zombie_read_sent:
                    self._zombie_read_sent = True
                    yield Read("zombie-pump", "c0", "k")
                if stale:
                    handle = module.Transaction("T", 1, {("c0", "k"): "new"})
                    yield from self.prepare(handle)

        _ZOMBIE_CLASS = ZombieInstance
    return _ZOMBIE_CLASS(runtime)


class Scene:
    """One run's factory, instance holder and scenario observations."""

    def __init__(self, *, zombie_first: bool = False) -> None:
        self.zombie_first = zombie_first
        self.holder: list[object] = []
        self.runtime: "Runtime | None" = None
        self.marks: dict[str, object] = {}

    def factory(self, runtime: "Runtime"):
        """Bind the runtime and return the factory the tape will call."""
        self.runtime = runtime
        module = reference()

        def create():
            if self.zombie_first and not runtime.detached():
                instance = zombie_instance(runtime)
            else:
                instance = module.ReferenceInstance(runtime)
            self.holder.append(instance)
            return instance

        return create

    @property
    def instance(self):
        """The currently attached instance, resolved on every use."""
        return self.holder[-1]


def task(name: str, txn: str, conversation, scene: Scene) -> TaskSpec:
    """A task whose conversation resolves the attached instance each step."""
    return TaskSpec(name, txn, lambda: conversation(scene))


def reference_tape(template: Tape, scene: Scene, tasks: tuple[TaskSpec, ...]) -> Tape:
    """Replace a frozen template's workload and factory, keeping everything else."""
    return dataclasses.replace(
        template, tasks=tasks, stub_factory=scene.factory
    )


# ----------------------------------------------------------------------
# Reference-driven conversations, one group per frozen fixture.
# ----------------------------------------------------------------------


def first_fixture_conversation(scene: Scene):
    """C1: full commit, phased commit applying one cell, crash, post-crash reads."""
    tx0 = yield from scene.instance.begin("T0", 1)
    yield from scene.instance.write(tx0, "c0", "k", "old")
    yield from scene.instance.write(tx0, "c1", "k", "old")
    yield from scene.instance.commit(tx0, commit_ts=3)

    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.write(tx, "c1", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T", "c0")

    txr = yield from scene.instance.begin("R", 10)
    yield from scene.instance.read(txr, "c0", "k")
    yield from scene.instance.read(txr, "c1", "k")
    yield Crash()
    yield from scene.instance.read(txr, "c1", "k")
    yield from scene.instance.read(txr, "c0", "k")


def second_fixture_conversation(scene: Scene):
    """C2: two conflict-free commits, then four reads."""
    tx1 = yield from scene.instance.begin("T1", 1)
    yield from scene.instance.write(tx1, "c0", "k0", "a")
    yield from scene.instance.write(tx1, "c1", "k0", "a")
    yield from scene.instance.commit(tx1, commit_ts=3)

    tx2 = yield from scene.instance.begin("T2", 4)
    yield from scene.instance.write(tx2, "c0", "k1", "b")
    yield from scene.instance.write(tx2, "c1", "k1", "b")
    yield from scene.instance.commit(tx2, commit_ts=6)

    txr = yield from scene.instance.begin("R", 20)
    for cell, key in (("c0", "k0"), ("c1", "k0"), ("c0", "k1"), ("c1", "k1")):
        yield from scene.instance.read(txr, cell, key)


def third_fixture_coordinator(scene: Scene):
    """C3: prepare, release, wake the contender, park, then decide and apply."""
    tx = yield from scene.instance.begin("T1", 1)
    yield from scene.instance.write(tx, "c0", "k", "a")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.wake("T2")
    yield from scene.instance.park("T1", "await-contender")
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T1", "c0")
    yield from scene.instance.wake("T2")


def third_fixture_contender(scene: Scene):
    """C3: check the barrier while holding, release, park, then resolve."""
    tx = yield from scene.instance.begin("T2", 10)
    yield from scene.instance.park("T2", "await-prepare")
    if not (yield from scene.instance.acquire("T2")):
        yield from scene.instance.park("T2", "slot-unavailable")
        yield from scene.instance.acquire("T2")
    yield from scene.instance.write(tx, "c0", "k", "b")
    yield from scene.instance.attempt_read(tx, "c0", "k")
    yield from scene.instance.release("T2")
    yield from scene.instance.wake("T1")
    yield from scene.instance.park("T2", "prepared-barrier")
    yield from scene.instance.read(tx, "c0", "k")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.decide(tx, commit_ts=12)
    yield from scene.instance.apply("T2", "c0")


def fourth_fixture_holder(scene: Scene):
    """T1: hold the only slot, then commit at 3 and release."""
    tx = yield from scene.instance.begin("H", 1)
    yield from scene.instance.acquire("H")
    yield from scene.instance.write(tx, "c0", "k", "h")
    yield from scene.instance.commit(tx, commit_ts=3)


def fourth_fixture_contender(scene: Scene):
    """T1: commit at 5; the failed initial acquire parks without a slot."""
    tx = yield from scene.instance.begin("C", 1)
    yield from scene.instance.write(tx, "c0", "k", "c")
    yield from scene.instance.commit(tx, commit_ts=5)


def fifth_fixture_conversation(scene: Scene):
    """T2: begin at 10, read old, commit below 10, read new."""
    tx0 = yield from scene.instance.begin("T0", 1)
    yield from scene.instance.write(tx0, "c0", "k", "old")
    yield from scene.instance.commit(tx0, commit_ts=3)

    txr = yield from scene.instance.begin("R", 10)
    yield from scene.instance.read(txr, "c0", "k")

    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.commit(tx, commit_ts=5)
    yield from scene.instance.read(txr, "c0", "k")


def sixth_fixture_coordinator(scene: Scene):
    """T3: prepare, wake the reader, park, decide, apply, wake the reader."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.wake("R")
    yield from scene.instance.park("T", "await-reader")
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T", "c0")
    yield from scene.instance.wake("R")


def sixth_fixture_reader(scene: Scene):
    """T3: attempt the read, park on the barrier, then the published read."""
    txr = yield from scene.instance.begin("R", 10)
    yield from scene.instance.park("R", "await-prepare")
    yield from scene.instance.attempt_read(txr, "c0", "k")
    yield from scene.instance.wake("T")
    yield from scene.instance.park("R", "prepared-barrier")
    yield from scene.instance.read(txr, "c0", "k")


def seventh_fixture_conversation(scene: Scene):
    """T4: phased commit applying one cell, then a crash before the second."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.write(tx, "c1", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T", "c0")
    yield Crash()


def eighth_fixture_conversation(scene: Scene):
    """T5: decide at 3, then crash before applying; recovery applies."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.decide(tx, commit_ts=3)
    yield Crash()


# ----------------------------------------------------------------------
# Conversations for the property scenarios.
# ----------------------------------------------------------------------


def visibility_conversation(scene: Scene):
    """R1V1: an unapplied durable commit is invisible but not a barrier."""
    tx0 = yield from scene.instance.begin("T0", 1)
    yield from scene.instance.write(tx0, "c0", "k", "old")
    yield from scene.instance.write(tx0, "c1", "k", "old")
    yield from scene.instance.commit(tx0, commit_ts=3)

    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.write(tx, "c1", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T", "c0")

    txr = yield from scene.instance.begin("R", 10)
    first = yield from scene.instance.read(txr, "c1", "k")
    second = yield from scene.instance.read(txr, "c0", "k")
    scene.marks["values"] = [first, second]


def barrier_lifting_worker(scene: Scene):
    """R1B1: decide at 7 after preparing, park before applying, then apply."""
    tx0 = yield from scene.instance.begin("T0", 1)
    yield from scene.instance.write(tx0, "c0", "k", "old")
    yield from scene.instance.commit(tx0, commit_ts=3)

    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.wake("R")
    yield from scene.instance.decide(tx, commit_ts=7)
    yield from scene.instance.park("T", "await-gate")
    yield from scene.instance.apply("T", "c0")
    yield from scene.instance.wake("R")


def barrier_lifting_reader(scene: Scene):
    """R1B1: block on the barrier, read old after the decision, then read new."""
    txr = yield from scene.instance.begin("R", 10)
    yield from scene.instance.park("R", "await-prepare")
    old = yield from scene.instance.read(txr, "c0", "k")
    scene.marks["old"] = old
    scene.marks["r_parked"] = True
    yield from scene.instance.park("R", "await-apply")
    new = yield from scene.instance.read(txr, "c0", "k")
    scene.marks["new"] = new


def barrier_gate(scene: Scene):
    """R1B1: wake the worker only once the reader has parked for the apply."""
    while not scene.marks.get("r_parked"):
        yield Wake("gate-idle")
    for _ in range(64):
        yield Wake("T")


def no_visible_version_worker(scene: Scene):
    """R1W1: prepare at an empty cell, wake the reader, decide 5, apply 5."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.wake("R")
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T", "c0")


def no_visible_version_reader(scene: Scene):
    """R1W1: the published read waits for the apply and then returns new."""
    txr = yield from scene.instance.begin("R", 10)
    yield from scene.instance.park("R", "await-prepare")
    value = yield from scene.instance.read(txr, "c0", "k")
    scene.marks["value"] = value


def durability_conversation(scene: Scene):
    """R1D1: commit, record the reply point, then crash immediately."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    reply = yield from scene.instance.commit(tx, commit_ts=3)
    scene.marks["reply"] = reply
    scene.marks["reply_count"] = len(scene.runtime.trace_events())
    yield Crash()


def idempotent_conversation(scene: Scene):
    """R1I1: phased commit, crash, crash again, then a duplicate apply."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.write(tx, "c1", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T", "c0")
    yield Crash()
    yield Crash()
    yield from scene.instance.apply("T", "c1")


def fencing_conversation(scene: Scene):
    """R1E1: the affirmative pre-crash prepare, then a crash."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.prepare(tx)
    yield Crash()


def no_park_violator(scene: Scene):
    """Deliberately acquire a slot and park while holding it."""
    yield from scene.instance.begin("V", 1)
    yield from scene.instance.acquire("V")
    yield from scene.instance.park("V", "holds-slot")
