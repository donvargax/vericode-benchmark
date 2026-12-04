"""Contracts: each monitor rejects its near-miss and accepts its legal trace."""

from __future__ import annotations

import json
import unittest

import gate_support
from gate.check import Observed, Violation, applied_timeline, run_monitors
from harness.trace import Event

PROPERTIES = ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8")


def _observed(entry):
    return Observed.from_state(
        entry.events,
        entry.state,
        entry.acknowledged,
        cells=entry.cells,
        keys=entry.keys,
        status=entry.status,
    )


class CorpusMonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = gate_support.corpus()

    def test_every_legal_entry_has_zero_violations_from_every_monitor(self):
        control = self.corpus.entry("p5-park-while-holding-slot")
        self.assertNotEqual(
            run_monitors(_observed(control)),
            (),
            "the monitor detector must find a known violation",
        )
        legal = self.corpus.by_kind("legal")
        self.assertEqual(len(legal), 8)
        for entry in legal:
            with self.subTest(entry=entry.id):
                violations = run_monitors(_observed(entry))
                self.assertEqual(
                    violations,
                    (),
                    "; ".join(
                        f"{violation.property}/{violation.code}: "
                        f"{violation.detail}"
                        for violation in violations
                    ),
                )

    def test_every_near_miss_reports_its_declared_property_and_code(self):
        near_misses = self.corpus.by_kind("near-miss")
        self.assertEqual(len(near_misses), 8)
        for entry in near_misses:
            with self.subTest(entry=entry.id):
                violations = run_monitors(_observed(entry))
                self.assertNotEqual(violations, ())
                found = {
                    (violation.property, violation.code) for violation in violations
                }
                self.assertIn(
                    (entry.property, entry.intended_code),
                    found,
                    f"{entry.id} produced {sorted(found)}",
                )
                for violation in violations:
                    self.assertIn(violation.property, PROPERTIES)
                    self.assertIsInstance(violation.detail, str)
                    self.assertTrue(violation.detail)

    def test_applied_timeline_reconstructs_a_committed_apply(self):
        entry = self.corpus.entry("p3-legal")
        timeline = applied_timeline(_observed(entry))
        self.assertEqual(timeline[("c0", "k")], ((5, 3, "v"),))

    def test_violations_render_as_json(self):
        entry = self.corpus.entry("p3-read-ok-wrong-version")
        violations = run_monitors(_observed(entry))
        payload = json.dumps([violation.to_dict() for violation in violations])
        decoded = json.loads(payload)
        self.assertTrue(decoded)
        self.assertEqual(
            set(decoded[0]),
            {"property", "code", "seq", "detail"},
        )

    def test_p3_flags_a_read_before_the_decide_that_ends_the_barrier(self):
        events = (
            Event(1, 0, "prepare", (("txn", "T"), ("cell", "c0"), ("pts", 2))),
            Event(2, 0, "begin", (("txn", "R"), ("ts", 10))),
            Event(
                3,
                0,
                "read_ok",
                (("txn", "R"), ("cell", "c0"), ("key", "k"), ("value", "old")),
            ),
            Event(
                4,
                0,
                "decide",
                (("txn", "T"), ("decision", "commit"), ("cts", 5)),
            ),
            Event(5, 0, "apply", (("txn", "T"), ("cell", "c0"))),
        )
        state = {
            "epoch": 0,
            "prepared": [
                {"cell": "c0", "txn": "T", "pts": 2, "writeset": [["k", "new"]]}
            ],
            "decisions": [
                {"txn": "T", "decision": "commit", "commit_ts": 5, "epoch": 0}
            ],
            "applied": [{"txn": "T", "cell": "c0", "commit_ts": 5}],
            "versions": [
                {"cell": "c0", "key": "k", "commit_ts": 5, "value": "new"}
            ],
        }
        observed = Observed.from_state(
            events, state, cells=("c0",), keys=("k",), status="COMPLETED"
        )
        self.assertEqual(observed.decision("T").decision, "commit")
        found = {(violation.property, violation.code) for violation in run_monitors(observed)}
        self.assertIn(("P3", "read-ok-under-barrier"), found)

    def test_p2_flags_a_committed_cell_whose_prepared_record_was_cleared(self):
        events = (
            Event(1, 0, "begin", (("txn", "T"), ("ts", 1))),
            Event(2, 0, "prepare", (("txn", "T"), ("cell", "c0"), ("pts", 2))),
            Event(
                3,
                0,
                "decide",
                (("txn", "T"), ("decision", "commit"), ("cts", 3)),
            ),
            Event(4, 0, "crash"),
            Event(5, 1, "recover"),
            Event(6, 1, "abort", (("txn", "T"), ("cell", "c0"))),
        )
        state = {
            "epoch": 1,
            "prepared": [],
            "decisions": [
                {"txn": "T", "decision": "commit", "commit_ts": 3, "epoch": 0}
            ],
            "applied": [],
            "versions": [],
        }
        observed = Observed.from_state(
            events,
            state,
            {"T": ("commit",)},
            cells=("c0",),
            keys=("k",),
            status="COMPLETED",
        )
        found = {(violation.property, violation.code) for violation in run_monitors(observed)}
        self.assertIn(("P2", "committed-not-applied"), found)

    def test_p2_flags_a_prepared_record_that_survives_an_abort_across_recovery(self):
        events = (
            Event(1, 0, "begin", (("txn", "T"), ("ts", 1))),
            Event(2, 0, "prepare", (("txn", "T"), ("cell", "c0"), ("pts", 2))),
            Event(
                3,
                0,
                "decide",
                (("txn", "T"), ("decision", "abort"), ("cts", -1)),
            ),
            Event(4, 0, "crash"),
            Event(5, 1, "recover"),
        )
        state = {
            "epoch": 1,
            "prepared": [
                {"cell": "c0", "txn": "T", "pts": 2, "writeset": [["k", "v"]]}
            ],
            "decisions": [
                {"txn": "T", "decision": "abort", "commit_ts": -1, "epoch": 0}
            ],
            "applied": [],
            "versions": [],
        }
        observed = Observed.from_state(
            events, state, cells=("c0",), keys=("k",), status="COMPLETED"
        )
        found = {(violation.property, violation.code) for violation in run_monitors(observed)}
        self.assertIn(("P2", "prepared-survives-abort"), found)

    def test_p5_crash_clears_a_held_slot_before_a_post_recovery_park(self):
        events = (
            Event(1, 0, "begin", (("txn", "T"), ("ts", 1))),
            Event(2, 0, "acquire", (("owner", "T"), ("ok", True))),
            Event(3, 0, "crash"),
            Event(4, 1, "recover"),
            Event(5, 1, "park", (("txn", "T"), ("reason", "after-crash"))),
        )
        state = {
            "epoch": 1,
            "prepared": [],
            "decisions": [],
            "applied": [],
            "versions": [],
        }
        observed = Observed.from_state(
            events, state, cells=("c0",), keys=("k",), status="COMPLETED"
        )
        found = {(violation.property, violation.code) for violation in run_monitors(observed)}
        self.assertNotIn(("P5", "park-while-holding-slot"), found)

        without_crash = (
            Event(1, 0, "begin", (("txn", "T"), ("ts", 1))),
            Event(2, 0, "acquire", (("owner", "T"), ("ok", True))),
            Event(3, 0, "park", (("txn", "T"), ("reason", "while-held"))),
        )
        control = Observed.from_state(
            without_crash,
            {"epoch": 0, "prepared": [], "decisions": [], "applied": [], "versions": []},
            cells=("c0",),
            keys=("k",),
            status="COMPLETED",
        )
        control_found = {
            (violation.property, violation.code) for violation in run_monitors(control)
        }
        self.assertIn(("P5", "park-while-holding-slot"), control_found)

    def test_p5_deadlock_requires_an_unresolved_obligation(self):
        events = (
            Event(1, 0, "begin", (("txn", "T"), ("ts", 1))),
            Event(2, 0, "prepare", (("txn", "T"), ("cell", "c0"), ("pts", 2))),
        )
        state = {
            "epoch": 0,
            "prepared": [
                {"cell": "c0", "txn": "T", "pts": 2, "writeset": [["k", "v"]]}
            ],
            "decisions": [],
            "applied": [],
            "versions": [],
        }

        def codes(status):
            observed = Observed.from_state(
                events, state, cells=("c0",), keys=("k",), status=status
            )
            return {(violation.property, violation.code) for violation in run_monitors(observed)}

        self.assertIn(("P5", "deadlock"), codes("DEADLOCK"))
        self.assertNotIn(("P5", "deadlock"), codes("COMPLETED"))
        self.assertNotIn(("P5", "deadlock"), codes("STALL"))

    def test_p5_budget_exhaustion_is_a_violation(self):
        events = (Event(1, 0, "begin", (("txn", "T"), ("ts", 1))),)
        state = {
            "epoch": 0,
            "prepared": [],
            "decisions": [],
            "applied": [],
            "versions": [],
        }

        def codes(status):
            observed = Observed.from_state(
                events, state, cells=("c0",), keys=("k",), status=status
            )
            return {(violation.property, violation.code) for violation in run_monitors(observed)}

        self.assertIn(("P5", "budget-exhausted"), codes("BUDGET_EXHAUSTED"))
        self.assertNotIn(("P5", "budget-exhausted"), codes("COMPLETED"))

    def test_violation_is_frozen_and_typed(self):
        violation = Violation("P1", "conflicting-decision", 3, "detail")
        self.assertEqual(violation.seq, 3)
        with self.assertRaises(Exception):
            violation.code = "other"  # type: ignore[misc]
