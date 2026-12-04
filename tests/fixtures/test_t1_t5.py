"""Behavior contract for the T1-T5 worked tapes.

Each scenario runs its tape through ``Tape.run()`` and asserts the tape's
declared observation: the produced status, every declared expectation
holding (so the failure tuple is empty), and every declared trigger reached
on the produced trace.
"""

from __future__ import annotations

import unittest

from fixtures import checks, t1, t2, t3, t4, t5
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


class SlotStarvationTests(_DeclaredContract):
    def test_failed_acquisition_park_resolves_within_bound(self):
        self.assert_declared_contract(t1)


class CommitIntoThePastTests(_DeclaredContract):
    def test_commit_below_read_ts_is_visible_after_begin(self):
        self.assert_declared_contract(t2)


class PreparedBarrierTests(_DeclaredContract):
    def test_unresolved_prepared_write_blocks_the_read_until_resolution(self):
        self.assert_declared_contract(t3)


class CrashAfterFirstApplyTests(_DeclaredContract):
    def test_recovery_completes_the_second_apply_exactly_once(self):
        self.assert_declared_contract(t4)


class ZombiePumpTests(_DeclaredContract):
    def test_detached_pump_after_epoch_bump_cannot_mutate(self):
        self.assert_declared_contract(t5)
