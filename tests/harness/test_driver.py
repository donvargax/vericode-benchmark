"""Pinned contract for fair scheduling, park/wake, crash, zombie pumps and statuses."""

import unittest

from harness.driver import (
    Begin,
    Crash,
    Driver,
    Park,
    Read,
    ReadOk,
    Recover,
    RequestResolution,
    Retry,
    RunStatus,
    Wake,
)
from harness.runtime import Runtime


class _IdleProbe:
    """An instance whose pump returns without ever yielding a request."""

    def pump(self):
        yield from ()


class _ReadProbe:
    """An instance whose pump yields one read per invocation for a few turns."""

    def __init__(self):
        self.invocations = 0

    def pump(self):
        self.invocations += 1
        if self.invocations == 1:
            yield Read("boot", "c1", "k1")


class _CrashProbe:
    def __init__(self, label, log):
        self.label = label
        self.log = log

    def pump(self):
        yield from ()

    def recover(self):
        self.log.append(("recover-start", self.label))
        yield Read("boot", "c1", "k1")
        self.log.append(("recover-done", self.label))


class _ProbeFactory:
    def __init__(self):
        self.count = 0
        self.log = []

    def __call__(self):
        label = f"i{self.count}"
        self.count += 1
        return _CrashProbe(label, self.log)


class _NestedCrashProbe:
    """An instance whose recovery either crashes once or completes."""

    def __init__(self, label, log, crash_on_recover):
        self.label = label
        self.log = log
        self.crash_on_recover = crash_on_recover

    def pump(self):
        yield from ()

    def recover(self):
        self.log.append(("recover-start", self.label))
        if self.crash_on_recover:
            yield Crash()
            return
        yield Read("boot", "c1", "k1")
        self.log.append(("recover-done", self.label))


class _NestedCrashFactory:
    """Factory whose first replacement may crash inside ``recover()``."""

    def __init__(self, crash_on_first_replacement):
        self.count = 0
        self.log = []
        self.crash_on_first_replacement = crash_on_first_replacement

    def __call__(self):
        label = f"i{self.count}"
        crash = self.count == 1 and self.crash_on_first_replacement
        self.count += 1
        return _NestedCrashProbe(label, self.log, crash)


class _RetryPumpProbe:
    """An instance whose pump yields the task-only Retry sentinel."""

    def pump(self):
        yield Retry()


class _ResolutionPumpProbe:
    """An instance whose pump yields the driver-only RequestResolution sentinel."""

    def pump(self):
        yield RequestResolution("t1")


class _ZombieProbe:
    def __init__(self):
        self.invocations = 0

    def pump(self):
        self.invocations += 1
        if self.invocations <= 4:
            yield Read("z", "c1", "k1")

    def recover(self):
        yield Recover()


def _task_with_reads(txn, count):
    def gen():
        yield Begin(txn, 1)
        for _ in range(count):
            yield Read(txn, "c1", "k1")

    return gen


class FairnessTests(unittest.TestCase):
    def test_every_continuously_runnable_entry_appears_in_each_window(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=2, seed=0)
        runtime.bind_factory(_IdleProbe)
        runtime.attach_new()

        driver = Driver(runtime, window=4, budget=500, seed=None)
        for name in ("alpha", "beta", "gamma"):
            driver.add_task(name, f"t-{name}", _task_with_reads(f"t-{name}", 8))

        run = driver.run()
        expected = {
            "task:alpha",
            "task:beta",
            "task:gamma",
            "pump:i0",
        }
        self.assertGreaterEqual(run.window, len(expected))
        self.assertGreaterEqual(len(run.schedule), 16)
        for start in range(0, 16 - len(expected) + 1):
            window = set(run.schedule[start : start + len(expected)])
            self.assertEqual(
                window,
                expected,
                f"window at {start} is unfair: "
                f"{run.schedule[start : start + len(expected)]}",
            )
        self.assertEqual(run.status, RunStatus.COMPLETED)


class ParkWakeTests(unittest.TestCase):
    def test_park_suspends_until_a_matching_wake_executes(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_ReadProbe)
        runtime.attach_new()

        driver = Driver(runtime, window=2, budget=200, seed=None)

        def waiter():
            yield Begin("t1", 1)
            yield Park("t1", "waiting")
            yield Retry()
            yield ReadOk("t1", "c1", "k1", "v1")

        def waker():
            yield Begin("t2", 1)
            yield Wake("t1")

        driver.add_task("waiter", "t1", waiter)
        driver.add_task("waker", "t2", waker)
        run = driver.run()
        self.assertEqual(run.status, RunStatus.COMPLETED)

        schedule = run.schedule
        waiter_positions = [
            index for index, label in enumerate(schedule) if label == "task:waiter"
        ]
        waker_positions = [
            index for index, label in enumerate(schedule) if label == "task:waker"
        ]
        self.assertGreaterEqual(len(waiter_positions), 3)
        self.assertGreaterEqual(len(waker_positions), 2)

        # The waiter's second turn executes Park; the waker's second turn
        # executes Wake.  The waiter must not be selected in between.
        park_position = waiter_positions[1]
        wake_position = waker_positions[1]
        self.assertLess(park_position, wake_position)
        self.assertEqual(
            [
                position
                for position in waiter_positions
                if park_position < position < wake_position
            ],
            [],
        )
        self.assertGreater(waiter_positions[2], wake_position)

        wake_event = next(
            index for index, event in enumerate(run.trace) if event.action == "wake"
        )
        resumed = [
            event
            for event in run.trace[wake_event + 1 :]
            if event.action == "read_ok"
            and ("txn", "t1") in event.fields
        ]
        self.assertTrue(resumed)


class CrashSequenceTests(unittest.TestCase):
    def test_recover_completes_before_fixed_order_reissue(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=2, seed=0)
        factory = _ProbeFactory()
        runtime.bind_factory(factory)
        runtime.attach_new()
        log = factory.log

        def crasher():
            yield Begin("tc", 1)
            yield Crash()
            log.append(("task", "crasher"))
            yield Read("tc", "c1", "k1")

        def first():
            yield Begin("ta", 1)
            log.append(("task", "a"))
            yield Read("ta", "c1", "k1")
            log.append(("task", "a", "again"))
            yield Read("ta", "c1", "k1")

        def second():
            yield Begin("tb", 1)
            log.append(("task", "b"))
            yield Read("tb", "c1", "k1")

        driver = Driver(runtime, window=4, budget=200, seed=None)
        driver.add_task("crasher", "tc", crasher)
        driver.add_task("first", "ta", first)
        driver.add_task("second", "tb", second)
        driver.run()

        fresh_recover_starts = sum(
            1 for entry in log if entry == ("recover-start", "i1")
        )
        old_recover_starts = sum(
            1 for entry in log if entry == ("recover-start", "i0")
        )
        self.assertEqual(fresh_recover_starts, 1)
        self.assertEqual(old_recover_starts, 0)

        recovered_at = log.index(("recover-done", "i1"))
        reissue_turns = [
            entry[1] for entry in log[recovered_at + 1 :] if entry[0] == "task"
        ]
        self.assertGreaterEqual(len(reissue_turns), 3)
        prefix = reissue_turns[:3]
        self.assertEqual(prefix, ["crasher", "a", "b"])
        for name in ("crasher", "a", "b"):
            self.assertEqual(prefix.count(name), 1)

    def test_nested_crash_reissues_each_in_flight_task_once(self):
        def build(*, recovery_crashes, a_crashes):
            runtime = Runtime(cells=["c1"], keys=["k1"], slots=2, seed=0)
            factory = _NestedCrashFactory(recovery_crashes)
            runtime.bind_factory(factory)
            runtime.attach_new()
            log = factory.log

            def crasher():
                yield Begin("tc", 1)
                yield Crash()
                while True:
                    log.append(("task", "crasher"))
                    yield Park("tc", "nested")
                    yield Retry()

            def a():
                yield Begin("ta", 1)
                if a_crashes:
                    log.append(("task", "a"))
                    yield Crash()
                while True:
                    log.append(("task", "a"))
                    yield Park("ta", "nested")
                    yield Retry()

            def b():
                yield Begin("tb", 1)
                while True:
                    log.append(("task", "b"))
                    yield Park("tb", "nested")
                    yield Retry()

            driver = Driver(runtime, window=4, budget=200, seed=None)
            driver.add_task("crasher", "tc", crasher)
            driver.add_task("a", "ta", a)
            driver.add_task("b", "tb", b)
            driver.run()
            return log

        for recovery_crashes, a_crashes in (
            (True, False),
            (False, True),
        ):
            with self.subTest(
                recovery_crashes=recovery_crashes, a_crashes=a_crashes
            ):
                log = build(
                    recovery_crashes=recovery_crashes, a_crashes=a_crashes
                )
                recovered_at = [
                    index
                    for index, entry in enumerate(log)
                    if entry[0] == "recover-done"
                ]
                self.assertTrue(
                    recovered_at, f"no recovery completed: {log!r}"
                )
                task_turns = [
                    entry[1]
                    for entry in log[recovered_at[-1] + 1 :]
                    if entry[0] == "task"
                ]
                self.assertEqual(
                    task_turns,
                    ["crasher", "a", "b"],
                    f"nested crash reissued tasks more than once: {log!r}",
                )


class ZombiePumpTests(unittest.TestCase):
    def test_detached_pump_is_scheduled_and_emits_its_old_epoch(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=2, seed=0)
        runtime.bind_factory(_ZombieProbe)
        runtime.attach_new()

        def crasher():
            yield Begin("tc", 1)
            yield Crash()
            yield Read("tc", "c1", "k1")

        driver = Driver(runtime, window=4, budget=200, seed=None)
        driver.add_task("crasher", "tc", crasher)
        run = driver.run()

        self.assertEqual(run.schedule[2], "task:crasher")
        self.assertIn("pump:i0", run.schedule[3:])
        self.assertIn("pump:i1", run.schedule[3:])

        crash_index = next(
            index
            for index, event in enumerate(run.trace)
            if event.action == "crash"
        )
        after_crash = run.trace[crash_index + 1 :]
        zombie_reads = [
            event
            for event in after_crash
            if event.epoch == 0 and event.action == "read"
        ]
        fresh_reads = [
            event
            for event in after_crash
            if event.epoch == 1 and event.action == "read"
        ]
        self.assertTrue(zombie_reads, "detached pump emitted no stale-epoch event")
        self.assertTrue(fresh_reads, "fresh instance emitted no new-epoch event")


class StatusTests(unittest.TestCase):
    def test_retry_without_a_same_turn_park_is_a_stall(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_IdleProbe)
        runtime.attach_new()

        def staller():
            yield Begin("t1", 1)
            yield Retry()

        driver = Driver(runtime, window=4, budget=100, seed=None)
        driver.add_task("stalls", "t1", staller)
        run = driver.run()

        self.assertEqual(run.status, RunStatus.STALL)
        self.assertIsNotNone(run.error)
        self.assertIn("stalls", run.error)
        self.assertIn("Retry", run.error)

    def test_parked_unresolved_transaction_deadlocks(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_IdleProbe)
        runtime.attach_new()

        def parker():
            yield Begin("t1", 1)
            yield Park("t1", "awaiting-resolution")
            yield Retry()

        driver = Driver(runtime, window=4, budget=100, seed=None)
        driver.add_task("parker", "t1", parker)
        run = driver.run()

        self.assertEqual(run.status, RunStatus.DEADLOCK)
        self.assertIsNone(runtime.decision("t1"))
        begun = [
            event
            for event in run.trace
            if event.action == "begin" and ("txn", "t1") in event.fields
        ]
        self.assertEqual(len(begun), 1)
        self.assertFalse(any(event.action == "wake" for event in run.trace))

    def test_resolution_requested_without_a_decision_deadlocks(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_IdleProbe)
        runtime.attach_new()

        def requester():
            yield Begin("t1", 1)
            yield RequestResolution("t1")

        driver = Driver(runtime, window=4, budget=100, seed=None)
        driver.add_task("requester", "t1", requester)
        run = driver.run()

        self.assertEqual(run.status, RunStatus.DEADLOCK)
        self.assertIsNone(runtime.decision("t1"))
        self.assertFalse(any(event.action == "wake" for event in run.trace))

    def test_resolution_requested_then_parked_without_a_decision_deadlocks(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_IdleProbe)
        runtime.attach_new()

        def requester():
            yield Begin("t1", 1)
            yield RequestResolution("t1")
            yield Park("t1", "awaiting-resolution")
            yield Retry()

        driver = Driver(runtime, window=4, budget=100, seed=None)
        driver.add_task("requester", "t1", requester)
        run = driver.run()

        self.assertEqual(run.status, RunStatus.DEADLOCK)
        self.assertIsNone(runtime.decision("t1"))

    def test_resolution_requested_before_begin_is_a_stall(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_IdleProbe)
        runtime.attach_new()

        def early():
            yield RequestResolution("t1")
            yield Begin("t1", 1)

        driver = Driver(runtime, window=4, budget=100, seed=None)
        driver.add_task("early", "t1", early)
        run = driver.run()

        self.assertEqual(run.status, RunStatus.STALL)
        self.assertIsNotNone(run.error)
        self.assertIn("RequestResolution", run.error)

    def test_pump_retry_is_a_stall(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_RetryPumpProbe)
        runtime.attach_new()

        driver = Driver(runtime, window=4, budget=100, seed=None)
        run = driver.run()

        self.assertEqual(run.status, RunStatus.STALL)
        self.assertIsNotNone(run.error)
        self.assertIn("pump", run.error)
        self.assertIn("Retry", run.error)

    def test_pump_resolution_is_a_stall(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_ResolutionPumpProbe)
        runtime.attach_new()

        def begun():
            yield Begin("t1", 1)
            yield Read("t1", "c1", "k1")

        driver = Driver(runtime, window=4, budget=100, seed=None)
        driver.add_task("begun", "t1", begun)
        run = driver.run()

        self.assertEqual(run.status, RunStatus.STALL)
        self.assertIsNotNone(run.error)
        self.assertIn("pump", run.error)
        self.assertIn("RequestResolution", run.error)

    def test_resolution_sentinel_loop_guard_is_a_stall(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_IdleProbe)
        runtime.attach_new()

        def looper():
            yield Begin("t1", 1)
            for _ in range(65):
                yield RequestResolution("t1")

        driver = Driver(runtime, window=4, budget=100, seed=None)
        driver.add_task("looper", "t1", looper)
        run = driver.run()

        self.assertEqual(run.status, RunStatus.STALL)
        self.assertIsNotNone(run.error)
        self.assertIn("looper", run.error)
        self.assertIn("64", run.error)

    def test_small_budget_is_exhausted(self):
        runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        runtime.bind_factory(_IdleProbe)
        runtime.attach_new()

        def endless():
            while True:
                yield Read("t1", "c1", "k1")

        driver = Driver(runtime, window=4, budget=3, seed=None)
        driver.add_task("endless", "t1", endless)
        run = driver.run()

        self.assertEqual(run.status, RunStatus.BUDGET_EXHAUSTED)
        self.assertEqual(run.steps, 3)


if __name__ == "__main__":
    unittest.main()
