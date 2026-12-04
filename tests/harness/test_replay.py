"""Pinned contract: a recorded schedule replays to byte-identical trace bytes."""

import unittest

from harness.driver import (
    AbortCell,
    Apply,
    Begin,
    Decide,
    Driver,
    DriverError,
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


class ReplayTests(unittest.TestCase):
    def test_recorded_schedule_replays_byte_identically(self):
        _, recorded_driver = _build(5)
        recorded = recorded_driver.run()
        self.assertEqual(recorded.status, RunStatus.COMPLETED)

        # The replay driver differs only in its fair-policy seed: replay must
        # execute the recorded labels, not reconstruct a schedule.
        _, replay_driver = _build(99)
        replayed = replay_driver.replay(recorded.schedule)
        self.assertEqual(replayed.trace_bytes(), recorded.trace_bytes())
        self.assertEqual(replayed.steps, recorded.steps)

        again = replay_driver.replay(recorded.schedule)
        self.assertEqual(again.trace_bytes(), recorded.trace_bytes())
        self.assertEqual(again.trace_bytes(), replayed.trace_bytes())
        self.assertEqual(again.steps, recorded.steps)

    def test_unrunnable_recorded_label_raises_driver_error(self):
        _, driver = _build(5)
        with self.assertRaises(DriverError):
            driver.replay(["task:not-registered"])


if __name__ == "__main__":
    unittest.main()
