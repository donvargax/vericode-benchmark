"""Behavior contracts: wait registration across a crash.

Each scenario drives a reference tape built from the single-slot T1 template.
A transaction emits its ``Read`` or ``Acquire`` request and is suspended when
the crash replaces the attached instance and clears the slot pool.  The wait
must be recomputed in the reissued turn against the fresh instance: a wait
blindly registered on the instance that the crash discarded is never drained,
and the run deadlocks.
"""

from __future__ import annotations

import unittest

import support
from fixtures import checks, t1
from harness.driver import Crash, RunStatus


def _read_writer(scene: support.Scene):
    """Buffer a write, prepare it durably, wake the reader, then crash."""
    tx = yield from scene.instance.begin("W", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.wake("R")
    yield Crash()


def _decided_read_writer(scene: support.Scene):
    """Prepare and decide durably, wake the reader, then crash before apply."""
    tx = yield from scene.instance.begin("W", 1)
    yield from scene.instance.write(tx, "c0", "k", "new")
    yield from scene.instance.prepare(tx)
    yield from scene.instance.decide(tx, commit_ts=5)
    yield from scene.instance.wake("R")
    yield Crash()


def _read_reader(scene: support.Scene):
    """Park until the writer's prepare, then issue the published read."""
    tx = yield from scene.instance.begin("R", 10)
    yield from scene.instance.park("R", "await-prepare")
    scene.marks["value"] = yield from scene.instance.read(tx, "c0", "k")


def _slot_holder(scene: support.Scene):
    """Take the only slot, buffer a write, then crash before releasing."""
    tx = yield from scene.instance.begin("H", 1)
    yield from scene.instance.acquire("H")
    yield from scene.instance.write(tx, "c0", "k", "h")
    yield Crash()


def _slot_contender(scene: support.Scene):
    """Commit at 5 after an initial acquire that fails while H holds the slot."""
    tx = yield from scene.instance.begin("C", 1)
    yield from scene.instance.write(tx, "c0", "k", "c")
    yield from scene.instance.commit(tx, commit_ts=5)


class ReadWindowTests(unittest.TestCase):
    def test_read_window_barrier_wait_survives_a_crash(self):
        scene = support.Scene()
        tape = support.reference_tape(
            t1.TAPE,
            scene,
            (
                support.task("writer", "W", _read_writer, scene),
                support.task("reader", "R", _read_reader, scene),
            ),
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace
        runtime = scene.runtime

        self.assertEqual(result.run.status, RunStatus.COMPLETED)
        self.assertIsNone(scene.marks["value"])
        first_read = checks.find_index(events, "read", txn="R")
        last_read = checks.find_last_index(events, "read", txn="R")
        crash = checks.find_index(events, "crash")
        self.assertTrue(checks.before(first_read, crash))
        self.assertTrue(checks.before(crash, last_read))
        record = checks.decision(view, "W")
        self.assertIsNotNone(record)
        self.assertEqual(record.decision, "abort")
        self.assertEqual(runtime.prepared("c0"), {})

    def test_read_window_apply_wait_survives_a_crash(self):
        scene = support.Scene()
        tape = support.reference_tape(
            t1.TAPE,
            scene,
            (
                support.task("writer", "W", _decided_read_writer, scene),
                support.task("reader", "R", _read_reader, scene),
            ),
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace

        self.assertEqual(result.run.status, RunStatus.COMPLETED)
        self.assertEqual(scene.marks["value"], "new")
        first_read = checks.find_index(events, "read", txn="R")
        read_ok = checks.find_index(events, "read_ok", txn="R")
        crash = checks.find_index(events, "crash")
        self.assertTrue(checks.before(first_read, crash))
        self.assertTrue(checks.before(crash, read_ok))
        self.assertEqual(checks.versions(view, "c0", "k"), ((5, "new"),))


class SlotWindowTests(unittest.TestCase):
    def test_slot_window_failed_acquire_survives_a_crash(self):
        scene = support.Scene()
        tape = support.reference_tape(
            t1.TAPE,
            scene,
            (
                support.task("holder", "H", _slot_holder, scene),
                support.task("contender", "C", _slot_contender, scene),
            ),
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace

        self.assertEqual(result.run.status, RunStatus.COMPLETED)
        self.assertLessEqual(result.run.steps, 2000)
        record = checks.decision(view, "C")
        self.assertIsNotNone(record)
        self.assertEqual((record.decision, record.commit_ts), ("commit", 5))
        self.assertEqual(checks.versions(view, "c0", "k"), ((5, "c"),))
        self.assertEqual(checks.parked_with_slot(view), ())
        failed = checks.find_index(events, "acquire", owner="C", ok=False)
        succeeded = checks.find_index(events, "acquire", owner="C", ok=True)
        crash = checks.find_index(events, "crash")
        self.assertIsNotNone(failed)
        self.assertIsNotNone(succeeded)
        self.assertTrue(checks.before(failed, crash))
        self.assertTrue(checks.before(crash, succeeded))
        self.assertGreaterEqual(checks.count(events, "release", owner="C"), 1)
        self.assertEqual(checks.count(events, "release", owner="H"), 0)
