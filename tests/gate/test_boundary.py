"""Contracts: gate-local property logic and a stdlib/harness/fixtures boundary."""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

import gate_support
import gate
from fixtures.registry import FIXTURES
from gate.check import Observed, run_monitors
from gate.tapes import build_tapes

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
GATE_ROOT = REPOSITORY_ROOT / "gate"
ALLOWED_ROOTS = set(sys.stdlib_module_names) | {"harness", "fixtures", "gate"}


def _imported_modules(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue
            module = node.module or ""
            for alias in node.names:
                if module:
                    yield node.lineno, f"{module}.{alias.name}"
                else:
                    yield node.lineno, alias.name


class ImportBoundaryTests(unittest.TestCase):
    def test_gate_modules_import_only_stdlib_harness_fixtures_and_gate(self):
        for path in sorted(GATE_ROOT.rglob("*.py")):
            for lineno, imported in _imported_modules(path):
                with self.subTest(path=str(path), line=lineno, imported=imported):
                    root = imported.split(".", 1)[0]
                    self.assertIn(root, ALLOWED_ROOTS)
                    self.assertFalse(imported.startswith("tests"))
                    self.assertNotEqual(imported, "fixtures.checks")

    def test_check_module_imports_no_predicate_and_no_test_module(self):
        source = (GATE_ROOT / "check.py").read_text(encoding="utf-8")
        self.assertNotIn("fixtures.checks", source)
        self.assertNotIn("from fixtures import checks", source)
        for _lineno, imported in _imported_modules(GATE_ROOT / "check.py"):
            self.assertFalse(imported.startswith("tests"))
            self.assertFalse(imported.startswith("fixtures.checks"))

    def test_gate_exports_the_public_gate_surface(self):
        for name in (
            "Observed",
            "Violation",
            "GateReport",
            "CorpusReport",
            "ReplayReport",
            "run_targeted",
            "check_corpus",
            "replay_times",
        ):
            with self.subTest(name=name):
                self.assertTrue(hasattr(gate, name))


class MonitorIndependenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = gate_support.corpus()

    def test_each_of_the_eight_legal_near_miss_pairs_renders_its_verdict(self):
        for property_id in ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8"):
            legal = next(
                entry
                for entry in self.corpus.entries
                if entry.property == property_id and entry.kind == "legal"
            )
            near_miss = next(
                entry
                for entry in self.corpus.entries
                if entry.property == property_id and entry.kind == "near-miss"
            )
            with self.subTest(property=property_id):
                self.assertEqual(run_monitors(_observed(legal)), ())
                found = {
                    (violation.property, violation.code)
                    for violation in run_monitors(_observed(near_miss))
                }
                self.assertIn((property_id, near_miss.intended_code), found)


class TapeConstructionTests(unittest.TestCase):
    def test_gate_tapes_preserve_every_frozen_run_parameter(self):
        tapes = build_tapes(gate_support.reference_factory)
        self.assertEqual(tuple(tape.id for tape in tapes), tuple(
            fixture.tape.id for fixture in FIXTURES
        ))
        for tape, fixture in zip(tapes, FIXTURES):
            template = fixture.tape
            with self.subTest(tape=tape.id):
                self.assertEqual(tape.cells, template.cells)
                self.assertEqual(tape.keys, template.keys)
                self.assertEqual(tape.slots, template.slots)
                self.assertEqual(tape.seed, template.seed)
                self.assertEqual(tape.window, template.window)
                self.assertEqual(tape.budget, template.budget)
                self.assertIsNot(template.tasks, tape.tasks)
                self.assertIsNotNone(tape.stub_factory)


def _observed(entry):
    return Observed.from_state(
        entry.events,
        entry.state,
        entry.acknowledged,
        cells=entry.cells,
        keys=entry.keys,
        status=entry.status,
    )
