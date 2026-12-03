"""Contracts: abstract coverage and observed triggers stay separate."""

from __future__ import annotations

import json
import unittest

import gate_support
from gate.check import ABSTRACT_COVERAGE, abstract_coverage

PROPERTIES = ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8")


class ReportSeparationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = gate_support.reference_report().to_dict()
        cls.null = gate_support.null_report().to_dict()
        cls.corpus = gate_support.corpus_report().to_dict()

    def test_gate_report_is_json_serializable(self):
        decoded = json.loads(json.dumps(self.reference))
        self.assertTrue(decoded["ok"])
        self.assertEqual(len(decoded["tapes"]), 8)

    def test_corpus_report_is_json_serializable_and_has_no_observed_triggers(self):
        decoded = json.loads(json.dumps(self.corpus))
        self.assertTrue(decoded["ok"])
        self.assertIn("abstract_coverage", decoded)
        self.assertNotIn("observed_triggers", decoded)

    def test_abstract_coverage_is_the_declarative_constant(self):
        self.assertEqual(ABSTRACT_COVERAGE["source"], "declarative")
        self.assertEqual(
            tuple(ABSTRACT_COVERAGE["properties"]), PROPERTIES
        )
        self.assertEqual(
            set(self.reference["abstract_coverage"]),
            {"source", "properties"},
        )
        self.assertEqual(
            self.reference["abstract_coverage"], abstract_coverage()
        )

    def test_abstract_coverage_is_byte_equal_across_submissions(self):
        self.assertEqual(
            self.reference["abstract_coverage"], self.null["abstract_coverage"]
        )
        self.assertEqual(
            self.reference["abstract_coverage"], self.corpus["abstract_coverage"]
        )

    def test_observed_triggers_come_only_from_submission_traces(self):
        reference = self.reference["observed_triggers"]
        null = self.null["observed_triggers"]
        self.assertEqual(reference["source"], "submission-traces")
        self.assertEqual(null["source"], "submission-traces")
        self.assertEqual(len(reference["union"]), 8)
        self.assertEqual(null["union"], [])
        self.assertTrue(all(reference["tapes"].values()))
        self.assertTrue(all(not names for names in null["tapes"].values()))

    def test_observed_trigger_names_are_the_frozen_trigger_expectations(self):
        names = set(self.reference["observed_triggers"]["union"])
        self.assertIn("stale-epoch pump read after recover", names)
        self.assertIn("failed acquisition before parking", names)
        self.assertEqual(len(names), 8)

    def test_per_tape_shape_carries_failures_and_vacuity(self):
        expected_keys = {
            "id",
            "fixture_failures",
            "trigger_present",
            "vacuous",
            "violations",
            "replay",
            "status",
            "steps",
            "acknowledged",
            "error",
            "ok",
        }
        for tape in self.reference["tapes"] + self.null["tapes"]:
            self.assertEqual(set(tape), expected_keys)
        self.assertTrue(any(tape["vacuous"] for tape in self.null["tapes"]))
        self.assertTrue(
            all(tape["fixture_failures"] for tape in self.null["tapes"])
        )

    def test_neither_coverage_field_is_derived_from_the_other(self):
        self.assertEqual(
            set(self.reference["abstract_coverage"]["properties"]),
            set(PROPERTIES),
        )
        observed = self.reference["observed_triggers"]
        self.assertNotEqual(
            set(observed["tapes"]),
            set(self.reference["abstract_coverage"]["properties"]),
        )
        self.assertNotIn("abstract_coverage", observed)
        self.assertNotIn("observed_triggers", self.reference["abstract_coverage"])

    def test_mutating_a_returned_coverage_copy_does_not_change_the_constant(self):
        copy = abstract_coverage()
        copy["properties"].pop("P1")
        self.assertIn("P1", abstract_coverage()["properties"])
        self.assertIn("P1", ABSTRACT_COVERAGE["properties"])
