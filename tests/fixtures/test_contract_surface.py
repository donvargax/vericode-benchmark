"""Contract: expectations are evaluable and fixtures stay isolated.

Every fixture declares exactly one trigger expectation and at least one
observation, its expectation ID matches its tape ID, and evaluating the
expectations against a produced view returns a tuple of ``Failure`` values.
No fixture imports a reference implementation, gate, mutant set or bundle.
"""

from __future__ import annotations

import ast
import pathlib
import unittest

import fixtures
from fixtures import registry
from fixtures.checks import OBSERVATION, TRIGGER, Expected, Failure

_FORBIDDEN_ROOTS = frozenset({"reference", "gate", "mutants", "bundle"})


def _import_roots(source: str, filename: str = "<source>") -> frozenset[str]:
    """The top-level module of every absolute import in ``source``."""
    roots: set[str] = set()
    for node in ast.walk(ast.parse(source, filename=filename)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                roots.add(node.module.split(".", 1)[0])
    return frozenset(roots)


def _forbidden_imports_from_source(
    source: str, filename: str = "<source>"
) -> tuple[str, ...]:
    """The forbidden import roots found in ``source``, sorted."""
    return tuple(sorted(_import_roots(source, filename) & _FORBIDDEN_ROOTS))


class FixtureContractSurfaceTests(unittest.TestCase):
    def test_every_fixture_declares_an_evaluable_expectation(self):
        for fixture in registry.FIXTURES:
            fixture_id = fixture.tape.id
            with self.subTest(fixture=fixture_id):
                expected = fixture.expected
                self.assertIsInstance(expected, Expected)
                self.assertEqual(expected.id, fixture.tape.id)

                triggers = [
                    expectation
                    for expectation in expected.expectations
                    if expectation.kind == TRIGGER
                ]
                observations = [
                    expectation
                    for expectation in expected.expectations
                    if expectation.kind == OBSERVATION
                ]
                self.assertEqual(
                    len(triggers),
                    1,
                    f"{fixture_id}: expected exactly one trigger, "
                    f"found {len(triggers)}",
                )
                self.assertGreaterEqual(
                    len(observations),
                    1,
                    f"{fixture_id}: expected at least one observation",
                )

                result = fixture.tape.run()
                failures = expected.evaluate(result.view())
                self.assertIsInstance(failures, tuple)
                self.assertTrue(
                    all(isinstance(failure, Failure) for failure in failures),
                    f"{fixture_id}: evaluate() returned a non-Failure value",
                )


class FixtureIsolationTests(unittest.TestCase):
    def test_fixtures_import_no_implementation_or_gate_module(self):
        self.assertEqual(
            _forbidden_imports_from_source(
                "import reference\n", "<positive-control>"
            ),
            ("reference",),
            "the import detector did not flag its in-test positive control",
        )

        fixtures_dir = pathlib.Path(fixtures.__file__).resolve().parent
        offenders: list[str] = []
        for path in sorted(fixtures_dir.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            for root in _forbidden_imports_from_source(source, str(path)):
                offenders.append(f"{path.name}: {root}")

        self.assertEqual(
            offenders,
            [],
            "fixtures import an implementation, gate, mutant or bundle "
            f"module: {offenders}",
        )
