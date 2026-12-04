"""Contracts: the reference passes the targeted gate and its fault tapes work."""

from __future__ import annotations

import unittest

import gate_support
from fixtures.registry import FIXTURES
from gate.tapes import tape_for


def _event_field(event, name):
    for key, value in event.fields:
        if key == name:
            return value
    raise KeyError(name)


class TargetedReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = gate_support.reference_report()

    def test_the_reference_passes_the_gate(self):
        self.assertTrue(self.report.ok)

    def test_all_eight_tapes_run_in_registry_order(self):
        self.assertEqual(
            tuple(tape.id for tape in self.report.tapes),
            tuple(fixture.tape.id for fixture in FIXTURES),
        )

    def test_no_frozen_expectation_fails_and_every_trigger_holds(self):
        for tape in self.report.tapes:
            with self.subTest(tape=tape.id):
                self.assertEqual(tape.fixture_failures, ())
                self.assertTrue(tape.trigger_present)
                self.assertFalse(tape.vacuous)

    def test_no_monitor_raises_a_violation_on_the_reference(self):
        from gate.check import Observed, run_monitors

        control = gate_support.corpus().entry("p5-park-while-holding-slot")
        self.assertNotEqual(
            run_monitors(
                Observed.from_state(
                    control.events,
                    control.state,
                    control.acknowledged,
                    cells=control.cells,
                    keys=control.keys,
                    status=control.status,
                )
            ),
            (),
            "the monitor detector must find a known violation",
        )
        for tape in self.report.tapes:
            with self.subTest(tape=tape.id):
                self.assertEqual(tape.violations, ())

    def test_every_tape_replays_identically_three_of_three(self):
        for tape in self.report.tapes:
            with self.subTest(tape=tape.id):
                self.assertIsNotNone(tape.replay)
                assert tape.replay is not None
                self.assertTrue(tape.replay.identical)
                self.assertEqual(tape.replay.times, 3)
                self.assertEqual(len(tape.replay.digests), 3)
                self.assertEqual(len(set(tape.replay.digests)), 1)
                self.assertEqual(len(set(tape.replay.steps)), 1)

    def test_t4_records_two_equal_retried_commit_replies(self):
        tape = self.report.tape("T4")
        replies = tape.acknowledged["T"]
        self.assertEqual(replies, ("commit", "commit"))
        self.assertEqual(len(set(replies)), 1)

    def test_p7_flags_two_differing_recorded_replies(self):
        from gate.check import Observed, run_monitors

        entry = gate_support.corpus().entry("p1-legal")
        observed = Observed.from_state(
            entry.events,
            entry.state,
            {"T": ("commit", "abort")},
            cells=entry.cells,
            keys=entry.keys,
            status=entry.status,
        )
        found = {
            (violation.property, violation.code)
            for violation in run_monitors(observed)
        }
        self.assertIn(("P7", "inconsistent-retried-decision"), found)

    def test_t5_zombie_reads_at_a_stale_epoch_without_mutating(self):
        result = tape_for("T5", gate_support.reference_factory).run()
        events = result.run.trace
        recover_indices = tuple(
            index for index, event in enumerate(events) if event.action == "recover"
        )
        self.assertEqual(len(recover_indices), 1)
        recover_index = recover_indices[0]
        zombies = [
            (index, event)
            for index, event in enumerate(events)
            if event.action == "read"
            and _event_field(event, "txn") == "zombie-pump"
        ]
        self.assertTrue(zombies)
        self.assertTrue(
            any(index > recover_index and event.epoch == 0 for index, event in zombies)
        )
        self.assertEqual(result.runtime.epoch(), 1)
        record = result.runtime.decision("T")
        self.assertIsNotNone(record)
        assert record is not None
        self.assertEqual((record.decision, record.commit_ts, record.epoch), ("commit", 3, 0))
        self.assertEqual(result.runtime.versions("c0", "k"), ((3, "new"),))
        for event in events[recover_index + 1 :]:
            if event.action in {"prepare", "apply", "decide", "abort"}:
                self.assertGreaterEqual(event.epoch, 1)

    def test_c1_and_t4_crash_replacements_are_submission_instances(self):
        from reference.impl import ReferenceInstance

        for fixture_id in ("C1", "T4"):
            with self.subTest(fixture=fixture_id):
                result = tape_for(fixture_id, gate_support.reference_factory).run()
                self.assertIsInstance(result.runtime.attached(), ReferenceInstance)
                self.assertTrue(result.runtime.detached())
                self.assertIsInstance(result.runtime.detached()[0], ReferenceInstance)
