"""Contracts: a tape whose declared trigger is absent is vacuous and fails."""

from __future__ import annotations

import unittest

import gate_support
from gate.check import TapeReport
from gate.replay import ReplayReport


class VacuityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = gate_support.null_report()

    def test_the_inert_submission_fails_the_gate(self):
        self.assertFalse(self.report.ok)

    def test_every_tape_is_vacuous_and_not_ok(self):
        self.assertEqual(len(self.report.tapes), 8)
        for tape in self.report.tapes:
            with self.subTest(tape=tape.id):
                self.assertTrue(tape.vacuous)
                self.assertFalse(tape.trigger_present)
                self.assertFalse(tape.ok)

    def test_every_tape_completes_without_its_declared_trigger(self):
        for tape in self.report.tapes:
            with self.subTest(tape=tape.id):
                self.assertEqual(tape.status, "completed")
                self.assertIsNone(tape.error)

    def test_the_inert_trace_raises_no_monitor_violation(self):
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

    def test_no_vacuous_tape_counts_as_passing(self):
        self.assertFalse(any(tape.ok for tape in self.report.tapes))
        self.assertFalse(self.report.ok)

    def test_vacuity_is_distinct_from_fixture_failures(self):
        vacuously_clean = TapeReport(
            id="synthetic",
            fixture_failures=(),
            trigger_present=False,
            vacuous=True,
            violations=(),
            replay=ReplayReport(
                times=1,
                identical=True,
                digests=("digest",),
                steps=(0,),
                schedules=((),),
            ),
            status="completed",
            steps=0,
            acknowledged={},
            error=None,
        )
        self.assertFalse(vacuously_clean.ok)
        with_trigger = TapeReport(
            id="synthetic",
            fixture_failures=(),
            trigger_present=True,
            vacuous=False,
            violations=(),
            replay=vacuously_clean.replay,
            status="completed",
            steps=0,
            acknowledged={},
            error=None,
        )
        self.assertTrue(with_trigger.ok)
