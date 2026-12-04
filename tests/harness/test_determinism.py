"""Pinned contract: two independent runs of the same seeded tape are byte-identical."""

import unittest

from harness.driver import (
    AbortCell,
    Apply,
    Begin,
    Decide,
    Driver,
    Prepare,
    Acquire,
    Read,
    ReadOk,
    Release,
    Vote,
    Write,
    RunStatus,
)
from harness.runtime import Runtime


class _PumpProbe:
    def __init__(self):
        self.invocations = 0

    def pump(self):
        self.invocations += 1
        if self.invocations == 1:
            yield Read("boot", "c1", "k1")
            yield Vote("boot", "c1", True)
        return


def _alpha():
    yield Begin("t1", 1)
    yield Acquire("o1")
    yield Prepare("o1", "t1", "c1", 2, (("k1", "v1"),))
    yield Decide("o1", "t1", "commit", 4)
    yield Apply("o1", "t1", "c1")
    yield Release("o1")


def _beta():
    yield Begin("t2", 1)
    yield Read("t2", "c1", "k1")
    yield ReadOk("t2", "c1", "k1", "v1")
    yield Vote("t2", "c1", True)


def _gamma():
    yield Begin("t3", 2)
    yield Acquire("o3")
    yield Prepare("o3", "t3", "c1", 3, (("k1", "v2"),))
    yield AbortCell("o3", "t3", "c1")
    yield Release("o3")


def _delta():
    yield Begin("t4", 3)
    yield Write("t4", "c1", "k1")
    yield Read("t4", "c2", "k2")


def _build(seed):
    runtime = Runtime(cells=["c1", "c2"], keys=["k1", "k2"], slots=2, seed=seed)
    probes = []

    def factory():
        probe = _PumpProbe()
        probes.append(probe)
        return probe

    runtime.bind_factory(factory)
    runtime.attach_new()
    driver = Driver(runtime, window=8, budget=500, seed=seed)
    driver.add_task("alpha", "t1", _alpha)
    driver.add_task("beta", "t2", _beta)
    driver.add_task("gamma", "t3", _gamma)
    driver.add_task("delta", "t4", _delta)
    return runtime, driver


class SameTapeDeterminismTests(unittest.TestCase):
    def test_two_independent_runs_are_byte_identical(self):
        _, first_driver = _build(11)
        first = first_driver.run()

        _, second_driver = _build(11)
        second = second_driver.run()

        self.assertEqual(first.status, RunStatus.COMPLETED)
        self.assertEqual(second.status, RunStatus.COMPLETED)
        self.assertEqual(first.trace_bytes(), second.trace_bytes())
        self.assertEqual(first.schedule, second.schedule)
        self.assertEqual(first.steps, second.steps)
        self.assertEqual(first.status, second.status)

        actions = {event.action for event in first.trace}
        self.assertGreaterEqual(len(actions), 2)
        labels = set(first.schedule)
        for name in ("alpha", "beta", "gamma", "delta"):
            self.assertIn(f"task:{name}", labels)


if __name__ == "__main__":
    unittest.main()
