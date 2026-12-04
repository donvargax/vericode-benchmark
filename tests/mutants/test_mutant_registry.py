"""Contract: the mutant registry is exactly the thirteen calibrated mutants.

The registry holds ``m1``..``m13`` in order, every declared tape is one of
the eight frozen fixture ids, every declared property is one of P1..P8, an
unregistered id is refused, and every factory builds an implementation
object carrying the full protocol surface.
"""

from __future__ import annotations

import unittest

from fixtures.registry import IDS
from harness.runtime import Runtime
from mutants import registry

_METHODS = (
    "begin",
    "read",
    "write",
    "commit",
    "prepare",
    "decide",
    "apply",
    "acquire",
    "release",
    "park",
    "wake",
    "pump",
    "recover",
    "attempt_read",
)


def _runtime() -> Runtime:
    return Runtime(cells=["c1", "c2"], keys=["k1", "k2"], slots=1, seed=0)


class MutantRegistryTests(unittest.TestCase):
    def test_exactly_the_thirteen_mutants_are_registered_in_order(self):
        expected_ids = tuple(f"m{index}" for index in range(1, 14))
        registered_ids = tuple(spec.id for spec in registry.MUTANTS)

        self.assertEqual(registered_ids, expected_ids)
        self.assertEqual(registry.MUTANT_IDS, expected_ids)
        self.assertEqual(tuple(registry.BY_ID), expected_ids)
        self.assertEqual(len(set(registered_ids)), len(registered_ids))

        for spec in registry.MUTANTS:
            self.assertIs(registry.BY_ID[spec.id], spec)

    def test_every_declared_tape_and_property_is_known(self):
        expected_properties = {f"P{index}" for index in range(1, 9)}

        for spec in registry.MUTANTS:
            self.assertIn(spec.tape, IDS, f"{spec.id} names tape {spec.tape}")
            self.assertIn(
                spec.property,
                expected_properties,
                f"{spec.id} names property {spec.property}",
            )

    def test_an_unregistered_id_raises_key_error(self):
        with self.assertRaises(KeyError):
            registry.mutant_factory("missing")

    def test_every_factory_builds_the_full_protocol_surface(self):
        for spec in registry.MUTANTS:
            factory = registry.mutant_factory(spec.id)
            self.assertIs(registry.FACTORIES[spec.id], factory)
            instance = factory(_runtime())()
            self.assertIsInstance(instance, spec.instance)
            for method in _METHODS:
                self.assertTrue(
                    callable(getattr(instance, method, None)),
                    f"{spec.id} instance lacks callable {method}",
                )

        for spec in registry.MUTANTS:
            instance = registry.factory_for(spec.instance)(_runtime())()
            self.assertIsInstance(instance, spec.instance)
