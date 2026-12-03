"""Contract: the closed fixture registry is exactly the eight worked tapes.

The registry holds the eight IDs in order, each ID is unique and matches its
module's own ``TAPE.id`` and ``EXPECTED.id``, each entry binds that module's
objects, and ``by_id`` refuses an unregistered identifier.
"""

from __future__ import annotations

import unittest

from fixtures import c1, c2, c3, registry, t1, t2, t3, t4, t5

_MODULES = (
    ("C1", c1),
    ("C2", c2),
    ("C3", c3),
    ("T1", t1),
    ("T2", t2),
    ("T3", t3),
    ("T4", t4),
    ("T5", t5),
)


class FixtureRegistryTests(unittest.TestCase):
    def test_exactly_the_eight_fixture_ids_are_registered(self):
        expected_ids = ("C1", "C2", "C3", "T1", "T2", "T3", "T4", "T5")
        registered_ids = tuple(fixture.tape.id for fixture in registry.FIXTURES)

        self.assertEqual(
            registered_ids,
            expected_ids,
            f"registered fixture IDs are {registered_ids}",
        )
        self.assertEqual(registry.IDS, frozenset(expected_ids))
        self.assertEqual(
            len(registered_ids),
            len(set(registered_ids)),
            f"duplicate fixture IDs in {registered_ids}",
        )

        for fixture_id, module in _MODULES:
            fixture = registry.by_id(fixture_id)
            self.assertEqual(module.TAPE.id, fixture_id)
            self.assertEqual(module.EXPECTED.id, fixture_id)
            self.assertIs(fixture.tape, module.TAPE)
            self.assertIs(fixture.expected, module.EXPECTED)

        with self.assertRaises(KeyError):
            registry.by_id("C9")
