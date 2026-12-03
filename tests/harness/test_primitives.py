"""Pinned contract for the slot pool, epochs, crash/recover and the detached instance."""

import unittest

from harness.runtime import (
    ABORT_COMMIT_TS,
    DECISION_LOG,
    AbortMutation,
    DecideMutation,
    Runtime,
    SlotError,
    StepError,
)


class _Probe:
    """A factory-built instance with no protocol logic."""

    def __init__(self):
        self.calls = 0

    def touch(self):
        self.calls += 1


def _act(runtime, instance, call):
    runtime.begin_step(instance)
    result = call()
    event = runtime.end_step()
    return result, event


def _act_owned(runtime, instance, owner, call):
    runtime.begin_step(instance, owner=owner)
    result = call()
    event = runtime.end_step()
    return result, event


class SlotPoolTests(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        probes = []

        def factory():
            probe = _Probe()
            probes.append(probe)
            return probe

        self.runtime.bind_factory(factory)
        self.instance = self.runtime.attach_new()
        self.probes = probes

    def test_one_slot_pool_contends_and_releases(self):
        runtime = self.runtime
        instance = self.instance

        ok_a, event_a = _act(runtime, instance, lambda: runtime.acquire("a"))
        self.assertTrue(ok_a)
        self.assertEqual(event_a.action, "acquire")
        self.assertEqual(event_a.fields, (("owner", "a"), ("ok", True)))

        ok_b, event_b = _act(runtime, instance, lambda: runtime.acquire("b"))
        self.assertFalse(ok_b)
        self.assertEqual(event_b.action, "acquire")
        self.assertEqual(event_b.fields, (("owner", "b"), ("ok", False)))

        # The holder re-acquires idempotently without consuming another slot.
        ok_a2, event_a2 = _act(runtime, instance, lambda: runtime.acquire("a"))
        self.assertTrue(ok_a2)
        self.assertEqual(event_a2.fields, (("owner", "a"), ("ok", True)))
        ok_b2, _ = _act(runtime, instance, lambda: runtime.acquire("b"))
        self.assertFalse(ok_b2)

        freed, release_event = _act(runtime, instance, lambda: runtime.release("a"))
        self.assertIsNone(freed)
        self.assertEqual(release_event.action, "release")
        self.assertEqual(release_event.fields, (("owner", "a"),))
        self.assertFalse(runtime.held("a"))

        ok_b3, _ = _act(runtime, instance, lambda: runtime.acquire("b"))
        self.assertTrue(ok_b3)
        self.assertTrue(runtime.held("b"))

        self.assertEqual(runtime.steps(), 6)

    def test_releasing_an_unheld_owner_raises_slot_error(self):
        runtime = self.runtime
        instance = self.instance
        runtime.begin_step(instance)
        with self.assertRaises(SlotError):
            runtime.release("nobody")
        # The rejected action left the step empty; close it via the framing rule.
        with self.assertRaises(StepError):
            runtime.end_step()
        self.assertEqual(runtime.trace_events(), ())


class ParkWakeTests(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime(cells=["c1"], keys=["k1"], slots=1, seed=0)
        self.runtime.bind_factory(_Probe)
        self.instance = self.runtime.attach_new()

    def test_park_and_wake_emit_and_track_the_bound_txn(self):
        runtime = self.runtime
        instance = self.instance

        _, park_event = _act_owned(
            runtime, instance, "t1", lambda: runtime.park("why")
        )
        self.assertEqual(park_event.action, "park")
        self.assertEqual(park_event.fields, (("txn", "t1"), ("reason", "why")))
        self.assertTrue(runtime.parked("t1"))
        self.assertFalse(runtime.parked("t2"))

        _, wake_event = _act(runtime, instance, lambda: runtime.wake("t1"))
        self.assertEqual(wake_event.action, "wake")
        self.assertEqual(wake_event.fields, (("txn", "t1"),))
        self.assertFalse(runtime.parked("t1"))

    def test_crash_clears_the_parked_set(self):
        runtime = self.runtime
        instance = self.instance
        _act_owned(runtime, instance, "t1", lambda: runtime.park("why"))
        self.assertTrue(runtime.parked("t1"))

        crash_event = _act(runtime, instance, lambda: runtime.crash())[1]
        self.assertEqual(crash_event.action, "crash")
        self.assertFalse(runtime.parked("t1"))

    def test_park_without_a_bound_owner_raises_and_emits_nothing(self):
        runtime = self.runtime
        runtime.begin_step(self.instance)
        with self.assertRaises(StepError):
            runtime.park("why")
        with self.assertRaises(StepError):
            runtime.end_step()
        self.assertEqual(runtime.trace_events(), ())
        self.assertFalse(runtime.parked("t1"))


class CrashRecoverTests(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime(cells=["c1"], keys=["k1"], slots=2, seed=0)
        probes = []

        def factory():
            probe = _Probe()
            probes.append(probe)
            return probe

        self.runtime.bind_factory(factory)
        self.old = self.runtime.attach_new()
        self.probes = probes

    def test_crash_clears_pool_detaches_and_recover_restamps_attached(self):
        runtime = self.runtime
        old = self.old
        _act(runtime, old, lambda: runtime.acquire("a"))

        crash_event = _act(runtime, old, lambda: runtime.crash())[1]
        self.assertEqual(crash_event.action, "crash")
        self.assertEqual(crash_event.epoch, 0)
        self.assertFalse(runtime.held("a"))
        self.assertEqual(len(runtime.detached()), 1)
        self.assertTrue(any(obj is old for obj in runtime.detached()))
        self.assertTrue(any(obj is not old for obj in self.probes))

        fresh = runtime.attached()
        self.assertIsNot(fresh, old)
        self.assertIsNotNone(fresh)
        self.assertEqual(runtime.instance_id(old), "i0")
        self.assertEqual(runtime.instance_id(fresh), "i1")

        # The detached instance stays callable and keeps its old stamp.
        self.assertTrue(_act(runtime, old, lambda: runtime.acquire("b"))[0])
        self.assertTrue(runtime.held("b"))

        epoch, recover_event = _act(runtime, fresh, lambda: runtime.recover())
        self.assertEqual(epoch, 1)
        self.assertEqual(runtime.epoch(), 1)
        self.assertEqual(recover_event.action, "recover")
        self.assertEqual(recover_event.epoch, 1)

        stale_event = _act(
            runtime,
            old,
            lambda: runtime.mutate(
                "b", DECISION_LOG, DecideMutation("t-old", "commit", 5)
            ),
        )[1]
        self.assertEqual(stale_event.action, "decide")
        self.assertEqual(stale_event.epoch, 0)
        stale_record = runtime.decision("t-old")
        self.assertEqual(stale_record.commit_ts, 5)
        self.assertEqual(stale_record.epoch, 0)

        # The fresh attached instance records the new epoch.
        self.assertTrue(_act(runtime, fresh, lambda: runtime.acquire("c"))[0])
        fresh_event = _act(
            runtime,
            fresh,
            lambda: runtime.mutate(
                "c", DECISION_LOG, DecideMutation("t-new", "commit", 9)
            ),
        )[1]
        self.assertEqual(fresh_event.epoch, 1)
        self.assertEqual(runtime.decision("t-new").epoch, 1)

        # An abort record carries the sentinel commit_ts and the acting stamp.
        abort_event = _act(
            runtime,
            old,
            lambda: runtime.mutate("b", "c1", AbortMutation("t-abort")),
        )[1]
        self.assertEqual(abort_event.action, "abort")
        self.assertEqual(abort_event.epoch, 0)
        abort_record = runtime.decision("t-abort")
        self.assertEqual(abort_record.decision, "abort")
        self.assertEqual(abort_record.commit_ts, ABORT_COMMIT_TS)
        self.assertEqual(abort_record.epoch, 0)


if __name__ == "__main__":
    unittest.main()
