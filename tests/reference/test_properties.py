"""Behavior contracts: the reference's published protocol properties.

Each scenario drives a reference tape built from a frozen template and
asserts one property's exact relation over the produced trace and durable
state: cell-local visibility, the prepared barrier and its lifting,
durability before the reply, idempotent apply, epoch fencing, bounded
resolution, and replay determinism.
"""

from __future__ import annotations

import unittest

import support
from fixtures import c1, checks, t1, t3, t4, t5
from harness.driver import RunStatus


def _single(template, scene, name, txn, conversation):
    return support.reference_tape(
        template, scene, (support.task(name, txn, conversation, scene),)
    )


class VisibilityTests(unittest.TestCase):
    def test_r1v1_visibility_greatest_applied_below_read_ts(self):
        scene = support.Scene()
        tape = _single(
            c1.TAPE, scene, "director", "T0", support.visibility_conversation
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace

        self.assertEqual(scene.marks["values"], ["old", "new"])
        decide = checks.find_index(events, "decide", txn="T")
        first_read_ok = checks.find_index(events, "read_ok", txn="R")
        self.assertTrue(checks.after(first_read_ok, decide))
        self.assertEqual(
            checks.versions(view, "c0", "k"), ((3, "old"), (5, "new"))
        )
        self.assertEqual(checks.versions(view, "c1", "k"), ((3, "old"),))
        self.assertEqual(checks.indices(events, "park", txn="R"), ())


class BarrierLiftingTests(unittest.TestCase):
    def test_r1b1_barrier_lifting_on_the_durable_decision(self):
        scene = support.Scene()
        tape = support.reference_tape(
            t3.TAPE,
            scene,
            (
                support.task("worker", "T0", support.barrier_lifting_worker, scene),
                support.task("reader", "R", support.barrier_lifting_reader, scene),
                support.task("gate", "gate", support.barrier_gate, scene),
            ),
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace

        self.assertEqual(
            [scene.marks["old"], scene.marks["new"]], ["old", "new"]
        )
        decide = checks.find_index(events, "decide", txn="T")
        apply_t = checks.find_index(events, "apply", txn="T", cell="c0")
        old_ok = checks.find_index(
            events, "read_ok", txn="R", cell="c0", value="old"
        )
        new_ok = checks.find_index(
            events, "read_ok", txn="R", cell="c0", value="new"
        )
        self.assertTrue(checks.after(old_ok, decide))
        self.assertTrue(checks.before(old_ok, apply_t))
        self.assertTrue(checks.after(new_ok, apply_t))
        between = tuple(
            index
            for index in checks.indices(events, "park", txn="R")
            if checks.before(decide, index) and checks.before(index, old_ok)
        )
        self.assertEqual(between, (), "a park separated the decision and old")
        self.assertEqual(
            checks.versions(view, "c0", "k"), ((3, "old"), (7, "new"))
        )
        record = checks.decision(view, "T")
        self.assertIsNotNone(record)
        self.assertEqual(
            (record.decision, record.commit_ts), ("commit", 7)
        )


class NoVisibleVersionTests(unittest.TestCase):
    def test_r1w1_no_visible_version_waits_for_the_apply(self):
        scene = support.Scene()
        tape = support.reference_tape(
            t3.TAPE,
            scene,
            (
                support.task("worker", "T", support.no_visible_version_worker, scene),
                support.task("reader", "R", support.no_visible_version_reader, scene),
            ),
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace

        self.assertEqual(
            checks.versions(view, "c0", "k"), ((5, "new"),)
        )
        self.assertEqual(scene.marks["value"], "new")
        self.assertEqual(checks.count(events, "read_ok", txn="R"), 1)
        self.assertGreaterEqual(checks.count(events, "read", txn="R"), 2)
        self.assertEqual(
            checks.count(events, "park", txn="R", reason="await-apply"), 1
        )
        decide = checks.find_index(events, "decide", txn="T")
        apply_t = checks.find_index(events, "apply", txn="T", cell="c0")
        self.assertTrue(checks.before(decide, apply_t))
        self.assertEqual(checks.parked_with_slot(view), ())
        self.assertEqual(result.run.status, RunStatus.COMPLETED)


class DurabilityTests(unittest.TestCase):
    def test_r1d1_durability_before_the_reply(self):
        scene = support.Scene()
        tape = _single(
            t4.TAPE, scene, "director", "T", support.durability_conversation
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace
        runtime = scene.runtime

        record = runtime.decision("T")
        self.assertIsNotNone(record)
        self.assertEqual(scene.marks["reply"], "commit")
        decide = checks.find_index(events, "decide", txn="T")
        apply_t = checks.find_index(events, "apply", txn="T", cell="c0")
        crash = checks.find_index(events, "crash")
        reply_count = scene.marks["reply_count"]
        self.assertTrue(checks.before(decide, apply_t))
        self.assertLess(decide, reply_count)
        self.assertGreaterEqual(crash, reply_count)
        self.assertEqual(
            (record.decision, record.commit_ts, record.epoch),
            ("commit", 3, 0),
        )
        for txns in runtime.durable_get("prepared").values():
            if "T" in txns:
                self.assertEqual(record.decision, "commit")


class IdempotentApplyTests(unittest.TestCase):
    def test_r1i1_idempotent_apply_across_repeated_recovery(self):
        scene = support.Scene()
        tape = _single(
            t4.TAPE, scene, "director", "T", support.idempotent_conversation
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace

        self.assertEqual(
            checks.versions(view, "c1", "k"), ((5, "new"),)
        )
        applied = checks.applied(view)
        self.assertEqual(applied.get(("T", "c0")), 5)
        self.assertEqual(applied.get(("T", "c1")), 5)
        record = checks.decision(view, "T")
        self.assertIsNotNone(record)
        self.assertEqual(
            (record.decision, record.commit_ts), ("commit", 5)
        )
        self.assertEqual(checks.count(events, "recover"), 2)
        self.assertEqual(checks.count(events, "apply", txn="T", cell="c0"), 1)
        self.assertEqual(checks.count(events, "apply", txn="T", cell="c1"), 1)


class FencingTests(unittest.TestCase):
    def test_r1e1_epoch_fencing_refuses_the_zombie_mutation(self):
        scene = support.Scene(zombie_first=True)
        tape = _single(
            t5.TAPE, scene, "director", "T", support.fencing_conversation
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace

        self.assertEqual(checks.count(events, "prepare", txn="T"), 1)
        self.assertEqual(checks.stale_mutations_after_recover(view), ())
        prepare = checks.find_index(events, "prepare", txn="T")
        self.assertEqual(events[prepare].epoch, 0)
        self.assertEqual(checks.versions(view, "c0", "k"), ())


class BoundedResolutionTests(unittest.TestCase):
    def test_r1l1_bounded_resolution_and_slot_discipline(self):
        scene = support.Scene()
        tape = support.reference_tape(
            t1.TAPE,
            scene,
            (
                support.task("holder", "H", support.fourth_fixture_holder, scene),
                support.task("contender", "C", support.fourth_fixture_contender, scene),
            ),
        )
        result = tape.run()
        view = result.view()
        events = view.run.trace
        runtime = scene.runtime

        self.assertIsNotNone(runtime.decision("C"))
        self.assertEqual(result.run.status, RunStatus.COMPLETED)
        self.assertLessEqual(result.run.steps, 2000)
        self.assertEqual(checks.parked_with_slot(view), ())
        self.assertEqual(checks.count(events, "decide", txn="H"), 1)
        self.assertEqual(checks.count(events, "decide", txn="C"), 1)
        self.assertGreaterEqual(
            checks.count(events, "acquire", owner="C", ok=False), 1
        )
        self.assertGreaterEqual(checks.count(events, "park", txn="C"), 1)


class ReplayTests(unittest.TestCase):
    def test_r1r1_same_tape_replay_is_deterministic(self):
        first_scene = support.Scene()
        first = _single(
            t4.TAPE,
            first_scene,
            "director",
            "T",
            support.seventh_fixture_conversation,
        ).run()
        second_scene = support.Scene()
        second = _single(
            t4.TAPE,
            second_scene,
            "director",
            "T",
            support.seventh_fixture_conversation,
        ).run()

        actions = {event.action for event in first.run.trace}
        self.assertIn("decide", actions)
        self.assertIn("begin", actions)
        self.assertIn("recover", actions)
        self.assertIn("apply", actions)

        self.assertEqual(second.trace_bytes(), first.trace_bytes())
        self.assertEqual(second.run.steps, first.run.steps)

        replayed = first.replay()
        self.assertEqual(replayed.trace_bytes(), first.trace_bytes())
        self.assertEqual(replayed.run.steps, first.run.steps)


class NoParkHoldingSlotTests(unittest.TestCase):
    def test_no_park_while_holding_a_slot(self):
        carriers = (
            (
                t1.TAPE,
                (
                    support.fourth_fixture_holder,
                    support.fourth_fixture_contender,
                ),
                ("holder", "contender"),
                ("H", "C"),
            ),
            (
                t3.TAPE,
                (
                    support.sixth_fixture_coordinator,
                    support.sixth_fixture_reader,
                ),
                ("coordinator", "reader"),
                ("T", "R"),
            ),
        )
        for template, conversations, names, txns in carriers:
            with self.subTest(fixture=template.id):
                scene = support.Scene()
                tasks = tuple(
                    support.task(name, txn, conversation, scene)
                    for name, txn, conversation in zip(
                        names, txns, conversations
                    )
                )
                result = support.reference_tape(
                    template, scene, tasks
                ).run()
                view = result.view()
                self.assertEqual(result.run.status, RunStatus.COMPLETED)
                self.assertEqual(checks.parked_with_slot(view), ())
                self.assertGreater(checks.count(view.run.trace, "park"), 0)
                self.assertGreater(
                    checks.count(view.run.trace, "acquire", ok=True), 0
                )


class NoParkDetectorControlTests(unittest.TestCase):
    def test_no_park_detector_finds_a_holding_park(self):
        scene = support.Scene()
        result = support.reference_tape(
            t1.TAPE,
            scene,
            (support.task("violator", "V", support.no_park_violator, scene),),
        ).run()
        self.assertEqual(checks.parked_with_slot(result.view()), ("V",))
        self.assertEqual(result.run.status, RunStatus.DEADLOCK)
