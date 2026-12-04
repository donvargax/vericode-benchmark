"""Behavior contract for the C1-C3 worked tapes.

Each scenario runs its tape through ``Tape.run()`` and asserts the tape's
declared observation: the produced status, every declared expectation
holding (so the failure tuple is empty), and every declared trigger reached
on the produced trace.
"""

from __future__ import annotations

import unittest

from fixtures import c1, c2, c3, checks
from harness.driver import RunStatus


class _DeclaredContract(unittest.TestCase):
    """Shared assertion over a tape's declared, evaluable contract."""

    def assert_declared_contract(self, fixture) -> None:
        result = fixture.TAPE.run()
        view = result.view()

        detail = (
            ""
            if result.run.error is None
            else f" ({result.run.error})"
        )
        self.assertEqual(
            result.run.status,
            RunStatus.COMPLETED,
            f"{fixture.TAPE.id}: expected completed, got "
            f"{result.run.status.value} after {result.run.steps} steps{detail}",
        )

        failures = fixture.EXPECTED.evaluate(view)
        self.assertEqual(
            failures,
            (),
            f"{fixture.TAPE.id}: declared expectation(s) failed: "
            + "; ".join(
                f"{failure.kind}:{failure.expectation}: {failure.detail}"
                for failure in failures
            ),
        )

        for expectation in fixture.EXPECTED.expectations:
            if expectation.kind == checks.TRIGGER:
                self.assertTrue(
                    expectation.holds(view),
                    f"{fixture.TAPE.id}: trigger not reached: "
                    f"{expectation.name}: {expectation.detail}",
                )


class PartialVisibilityTests(_DeclaredContract):
    def test_partial_visibility_and_recovery(self):
        self.assert_declared_contract(c1)


class ConflictFreeCommitTests(_DeclaredContract):
    def test_conflict_free_commit_is_visible(self):
        self.assert_declared_contract(c2)


class ParkedContenderTests(_DeclaredContract):
    def test_single_slot_parked_contender_resolves_within_bound(self):
        self.assert_declared_contract(c3)
