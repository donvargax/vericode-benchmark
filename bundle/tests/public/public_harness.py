"""Shared support for the public Tessera property tests.

Each test builds one task conversation set, runs it under the harness
driver, and asserts a property over the finished run, the recorded client
handles and the runtime's durable views.  A submission is resolved lazily,
so this module imports without one and a test skips rather than failing
collection when no submission module is importable.

Nothing here reads a clock, the environment, the network or the filesystem,
and no run draws unseeded randomness: the runtime is seeded with ``0`` and
the driver runs in registration order with ``seed=None``.
"""

from __future__ import annotations

import unittest
from dataclasses import dataclass

from harness.driver import Driver
from harness.runtime import Runtime

__all__ = [
    "Outcome",
    "Scene",
    "run",
    "set_submission",
    "clear_submission",
    "find_index",
    "count",
    "park_while_holding",
    "stale_mutations",
]

_SUBMISSION = None


def set_submission(factory):
    """Install ``factory`` for later runs and return the previous value.

    ``factory`` is a submission factory: ``factory(runtime)`` returns a
    zero-argument factory building one implementation instance.
    """
    global _SUBMISSION
    previous = _SUBMISSION
    _SUBMISSION = factory
    return previous


def clear_submission():
    """Remove any installed submission factory and return the previous value."""
    global _SUBMISSION
    previous = _SUBMISSION
    _SUBMISSION = None
    return previous


def _submission():
    """The installed submission factory, or the lazily imported one."""
    if _SUBMISSION is not None:
        return _SUBMISSION
    try:
        import impl
    except ImportError as exc:
        raise unittest.SkipTest(
            "no submission module named impl is importable from this run"
        ) from exc
    return impl.instance_factory


class Scene:
    """One run's runtime, instance record and client-observed marks."""

    def __init__(self):
        self.runtime = None
        self.instances = []
        self.marks = {}

    def bind(self, runtime):
        """Remember the run's runtime and return this scene."""
        self.runtime = runtime
        return self

    def factory(self):
        """A harness factory that records every instance it builds."""
        submission = _submission()

        def create():
            instance = submission(self.runtime)()
            self.instances.append(instance)
            return instance

        return create

    @property
    def instance(self):
        """The most recently attached instance."""
        return self.instances[-1]


@dataclass(frozen=True, slots=True)
class Outcome:
    """A finished run: its scene, runtime and driver result."""

    scene: Scene
    runtime: Runtime
    run: object


def run(tasks, slots=1, cells=("c0", "c1"), keys=("k", "k0", "k1"), budget=2000):
    """Run ``tasks`` against a fresh injected submission.

    A task is ``(name, txn, conversation)`` where ``conversation(scene)``
    returns the task's generator.  The conversation resolves the current
    instance through ``scene.instance`` on every step, so a crash that
    attaches a new instance is followed automatically.
    """
    scene = Scene()
    runtime = Runtime(cells=cells, keys=keys, slots=slots, seed=0)
    scene.bind(runtime)
    runtime.bind_factory(scene.factory())
    runtime.attach_new()
    driver = Driver(runtime, window=8, budget=budget, seed=None)
    for name, txn, conversation in tasks:
        driver.add_task(
            name, txn, lambda conversation=conversation: conversation(scene)
        )
    return Outcome(scene, runtime, driver.run())


def find_index(events, action, **match):
    """The index of the first event with ``action`` and matching fields."""
    for index, event in enumerate(events):
        fields = dict(event.fields)
        if event.action == action and all(
            fields.get(name) == value for name, value in match.items()
        ):
            return index
    return None


def count(events, action, **match):
    """How many events have ``action`` and matching fields."""
    total = 0
    for event in events:
        fields = dict(event.fields)
        if event.action == action and all(
            fields.get(name) == value for name, value in match.items()
        ):
            total += 1
    return total


def park_while_holding(events):
    """Every ``park`` emitted while its transaction holds a lease slot.

    Slot ownership follows the harness convention that an owner's name is
    the transaction name.  A crash clears the volatile pool, so a later
    park is not attributed to a slot held before the crash.
    """
    held = set()
    bad = []
    for event in events:
        fields = dict(event.fields)
        if event.action == "acquire":
            if fields["ok"]:
                held.add(fields["owner"])
        elif event.action == "release":
            held.discard(fields["owner"])
        elif event.action == "crash":
            held.clear()
        elif event.action == "park" and fields["txn"] in held:
            bad.append(event)
    return tuple(bad)


def stale_mutations(events, durable_epoch):
    """Durable mutation events after the first recovery at an older epoch."""
    start = find_index(events, "recover")
    if start is None:
        return ()
    mutations = ("prepare", "apply", "decide", "abort")
    return tuple(
        event
        for event in events[start + 1 :]
        if event.action in mutations and event.epoch < durable_epoch
    )
