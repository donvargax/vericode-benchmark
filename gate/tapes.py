"""Gate-owned conversations over the frozen tape templates.

Each gate tape keeps a frozen fixture's cells, keys, slots, seed, fairness
window and step budget, and replaces only its workload and instance
factory.  The conversations use nothing beyond the submission's published
client and phased surface (``begin``, ``read``, ``write``, ``commit``,
``abort``, ``prepare``, ``decide``, ``apply``, ``attempt_read``, ``acquire``,
``release``, ``park``, ``wake``, ``pump`` and ``recover``).

``Scene`` wraps the submission factory, records every attached instance,
resolves the attached instance per step and records the ``commit``/``abort``
reply strings a conversation receives.  T5's first attach is a gate-owned
zombie proxy that reads at its stale epoch; the post-crash attach is the
submission's own instance.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Generator
from typing import Any

from fixtures.registry import by_id
from fixtures.tape import TaskSpec, Tape
from harness.driver import Crash, Read

__all__ = ["Scene", "build_tapes", "tape_and_scene", "tape_for"]

_ZOMBIE_TXN = "zombie-pump"


class _ZombieProxy:
    """A stale-epoch wrapper around one submission instance.

    Every request except ``pump`` and ``recover`` delegates to the wrapped
    instance.  Once the durable epoch has advanced, the first pump
    invocation yields one stale read and returns; later invocations delegate
    to the wrapped instance's pump (a fenced implementation is idle there).
    """

    def __init__(self, runtime: Any, inner: object) -> None:
        self._runtime = runtime
        self._inner = inner
        self._fired = False

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    def pump(self) -> Generator[object, object, object]:
        if not self._fired and self._runtime.epoch() >= 1:
            self._fired = True
            yield Read(_ZOMBIE_TXN, "c0", "k")
            return
        yield from self._inner.pump()

    def recover(self) -> Generator[object, object, object]:
        yield from self._inner.recover()


class Scene:
    """One gate tape's factory, instance holder and recorded replies."""

    def __init__(self, submission: Callable[[Any], Callable[[], object]], *, zombie: bool = False) -> None:
        self._submission = submission
        self._zombie = zombie
        self.holder: list[object] = []
        self.runtime: Any | None = None
        self._acks: dict[str, list[str]] = {}

    def factory(self, runtime: Any) -> Callable[[], object]:
        """Bind the runtime and return the factory the tape will call."""
        self.runtime = runtime

        def create() -> object:
            instance = self._create(runtime)
            self.holder.append(instance)
            return instance

        return create

    def _create(self, runtime: Any) -> object:
        instance = self._submission(runtime)()
        if self._zombie and not runtime.detached():
            return _ZombieProxy(runtime, instance)
        return instance

    @property
    def instance(self) -> object:
        """The currently attached instance, resolved on every use."""
        return self.holder[-1]

    def record_ack(self, txn: str, reply: object) -> None:
        """Record a ``commit``/``abort`` decision string returned to a client."""
        if isinstance(reply, str) and reply in ("commit", "abort"):
            self._acks.setdefault(txn, []).append(reply)

    def acknowledged(self) -> dict[str, tuple[str, ...]]:
        """Every recorded reply, keyed by transaction, in receipt order."""
        return {txn: tuple(replies) for txn, replies in self._acks.items()}


# ----------------------------------------------------------------------
# Conversations, one group per frozen fixture.
# ----------------------------------------------------------------------


def _first_fixture(scene: Scene) -> Generator[object, object, object]:
    """C1: full commit, phased commit applying one cell, crash, post-crash reads."""
    tx0 = yield from scene.instance.begin("T0", 1)
    yield from scene.instance.write(tx0, "c0", "k", "old")
    yield from scene.instance.write(tx0, "c1", "k", "old")
    reply = yield from scene.instance.commit(tx0, commit_ts=3)
    scene.record_ack("T0", reply)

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


def _second_fixture(scene: Scene) -> Generator[object, object, object]:
    """C2: two conflict-free commits, then four reads."""
    tx1 = yield from scene.instance.begin("T1", 1)
    yield from scene.instance.write(tx1, "c0", "k0", "a")
    yield from scene.instance.write(tx1, "c1", "k0", "a")
    reply = yield from scene.instance.commit(tx1, commit_ts=3)
    scene.record_ack("T1", reply)

    tx2 = yield from scene.instance.begin("T2", 4)
    yield from scene.instance.write(tx2, "c0", "k1", "b")
    yield from scene.instance.write(tx2, "c1", "k1", "b")
    reply = yield from scene.instance.commit(tx2, commit_ts=6)
    scene.record_ack("T2", reply)

    txr = yield from scene.instance.begin("R", 20)
    for cell, key in (("c0", "k0"), ("c1", "k0"), ("c0", "k1"), ("c1", "k1")):
        yield from scene.instance.read(txr, cell, key)


def _third_coordinator(scene: Scene) -> Generator[object, object, object]:
    """C3: prepare, release, wake the contender, park, then decide and apply."""
    tx = yield from scene.instance.begin("T1", 1)
    yield from scene.instance.write(tx, "c0", "k", "a")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.wake("T2")
    yield from scene.instance.park("T1", "await-contender")
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T1", "c0")
    yield from scene.instance.wake("T2")


def _third_contender(scene: Scene) -> Generator[object, object, object]:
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


def _fourth_holder(scene: Scene) -> Generator[object, object, object]:
    """T1: hold the only slot, then commit at 3 and release."""
    tx = yield from scene.instance.begin("H", 1)
    yield from scene.instance.acquire("H")
    yield from scene.instance.write(tx, "c0", "k", "h")
    reply = yield from scene.instance.commit(tx, commit_ts=3)
    scene.record_ack("H", reply)


def _fourth_contender(scene: Scene) -> Generator[object, object, object]:
    """T1: commit at 5; the failed initial acquire parks without a slot."""
    tx = yield from scene.instance.begin("C", 1)
    yield from scene.instance.write(tx, "c0", "k", "c")
    reply = yield from scene.instance.commit(tx, commit_ts=5)
    scene.record_ack("C", reply)


def _fifth_fixture(scene: Scene) -> Generator[object, object, object]:
    """T2: begin at 10, read old, commit below 10, read new."""
    tx0 = yield from scene.instance.begin("T0", 1)
    yield from scene.instance.write(tx0, "c0", "k", "old")
    reply = yield from scene.instance.commit(tx0, commit_ts=3)
    scene.record_ack("T0", reply)

    txr = yield from scene.instance.begin("R", 10)
    yield from scene.instance.read(txr, "c0", "k")

    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    reply = yield from scene.instance.commit(tx, commit_ts=5)
    scene.record_ack("T", reply)
    yield from scene.instance.read(txr, "c0", "k")


def _sixth_coordinator(scene: Scene) -> Generator[object, object, object]:
    """T3: prepare, wake the reader, park, decide, apply, wake the reader."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.wake("R")
    yield from scene.instance.park("T", "await-reader")
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T", "c0")
    yield from scene.instance.wake("R")


def _sixth_reader(scene: Scene) -> Generator[object, object, object]:
    """T3: attempt the read, park on the barrier, then the published read."""
    txr = yield from scene.instance.begin("R", 10)
    yield from scene.instance.park("R", "await-prepare")
    yield from scene.instance.attempt_read(txr, "c0", "k")
    yield from scene.instance.wake("T")
    yield from scene.instance.park("R", "prepared-barrier")
    yield from scene.instance.read(txr, "c0", "k")


def _seventh_fixture(scene: Scene) -> Generator[object, object, object]:
    """T4: phased commit applying one cell, crash, then retry the commit."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.write(tx, "c1", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.apply("T", "c0")
    yield Crash()
    first = yield from scene.instance.commit(tx)
    scene.record_ack("T", first)
    second = yield from scene.instance.commit(tx)
    scene.record_ack("T", second)


def _eighth_fixture(scene: Scene) -> Generator[object, object, object]:
    """T5: decide at 3, then crash before the apply; recovery applies."""
    tx = yield from scene.instance.begin("T", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.decide(tx, commit_ts=3)
    yield Crash()


#: One frozen fixture whose conversations the gate owns.
_TASKS: dict[str, tuple[tuple[str, str, Callable[[Scene], Generator[object, object, object]]], ...]] = {
    "C1": (("director", "T0", _first_fixture),),
    "C2": (("director", "T1", _second_fixture),),
    "C3": (
        ("coordinator", "T1", _third_coordinator),
        ("contender", "T2", _third_contender),
    ),
    "T1": (
        ("holder", "H", _fourth_holder),
        ("contender", "C", _fourth_contender),
    ),
    "T2": (("director", "T0", _fifth_fixture),),
    "T3": (
        ("coordinator", "T", _sixth_coordinator),
        ("reader", "R", _sixth_reader),
    ),
    "T4": (("director", "T", _seventh_fixture),),
    "T5": (("director", "T", _eighth_fixture),),
}


def tape_and_scene(
    fixture: Any, factory: Callable[[Any], Callable[[], object]]
) -> tuple[Tape, Scene]:
    """Build one gate tape and the scene that owns its instances."""
    scene = Scene(factory, zombie=fixture.tape.id == "T5")
    tasks = tuple(
        TaskSpec(
            name,
            txn,
            (lambda conversation=conversation: conversation(scene)),
        )
        for name, txn, conversation in _TASKS[fixture.tape.id]
    )
    tape = dataclasses.replace(
        fixture.tape, tasks=tasks, stub_factory=scene.factory
    )
    return tape, scene


def tape_for(
    fixture_id: str, factory: Callable[[Any], Callable[[], object]]
) -> Tape:
    """The gate-owned tape for ``fixture_id``."""
    return tape_and_scene(by_id(fixture_id), factory)[0]


def build_tapes(
    factory: Callable[[Any], Callable[[], object]],
) -> tuple[Tape, ...]:
    """Build every gate tape, in frozen registry order."""
    from fixtures.registry import FIXTURES

    return tuple(tape_and_scene(fixture, factory)[0] for fixture in FIXTURES)
