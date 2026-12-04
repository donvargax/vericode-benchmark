"""Contracts: a recorded schedule replays identically three times."""

from __future__ import annotations

import hashlib
import unittest

import gate_support
from gate.replay import ReplayReport, replay_times
from gate.tapes import tape_for
from harness.driver import DriverError


class _BrokenResult:
    class _Run:
        steps = 0
        schedule: tuple[str, ...] = ()

    run = _Run()

    def trace_bytes(self) -> bytes:
        return b""

    def replay(self):
        raise DriverError("recorded schedule ended before a terminal state")


class _ExplodingResult(_BrokenResult):
    def replay(self):
        raise RuntimeError("submission pump exploded")


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = tape_for("T2", gate_support.reference_factory).run()
        cls.report = replay_times(cls.result, 3)

    def test_replay_is_identical_three_times(self):
        self.assertIsInstance(self.report, ReplayReport)
        self.assertEqual(self.report.times, 3)
        self.assertTrue(self.report.identical)
        self.assertIsNone(self.report.error)

    def test_three_equal_sha256_digests_match_the_original_run(self):
        self.assertEqual(len(self.report.digests), 3)
        self.assertEqual(
            self.report.original_digest,
            hashlib.sha256(self.result.trace_bytes()).hexdigest(),
        )
        self.assertTrue(
            all(digest == self.report.original_digest for digest in self.report.digests)
        )

    def test_three_equal_step_counts_and_schedules(self):
        self.assertEqual(len(self.report.steps), 3)
        self.assertEqual(len(self.report.schedules), 3)
        self.assertTrue(all(count == self.result.run.steps for count in self.report.steps))
        self.assertTrue(
            all(
                schedule == tuple(self.result.run.schedule)
                for schedule in self.report.schedules
            )
        )

    def test_a_driver_error_is_recorded_instead_of_raised(self):
        report = replay_times(_BrokenResult(), 3)
        self.assertFalse(report.identical)
        self.assertEqual(
            report.error,
            "DriverError: recorded schedule ended before a terminal state",
        )
        self.assertEqual(report.digests, ())

    def test_a_non_driver_replay_failure_is_recorded_instead_of_raised(self):
        report = replay_times(_ExplodingResult(), 3)
        self.assertFalse(report.identical)
        self.assertEqual(report.error, "RuntimeError: submission pump exploded")
        self.assertEqual(report.digests, ())

    def test_non_positive_times_are_refused(self):
        with self.assertRaises(ValueError):
            replay_times(self.result, 0)

    def test_report_renders_as_json(self):
        import json

        decoded = json.loads(json.dumps(self.report.to_dict()))
        self.assertEqual(decoded["times"], 3)
        self.assertEqual(len(decoded["digests"]), 3)
