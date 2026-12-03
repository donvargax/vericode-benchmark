"""Behavior contracts MC1-MC5 for mutant calibration.

One calibration runs the thirteen registered mutants and the reference
through the targeted gate, once per pytest session; every scenario reads
that report.  The module also holds the inert, reference-substituted and
per-run-varying submission factories used to reconstruct MC1, MC2 and
MC3/MC5 against the base revision, where the package under test does not
yet exist.
"""

from __future__ import annotations

import functools
import itertools
import json
import unittest

from harness.driver import Read
from mutants.calibration import calibrate
from mutants.registry import BY_ID, MUTANT_IDS
from reference.impl import ReferenceInstance, instance_factory as reference_instance_factory


# ----------------------------------------------------------------------
# Scenario assertions, shared with the reconstructed snapshot runs
# ----------------------------------------------------------------------


def assert_all_caught(report):
    """MC1: every mutant is caught on its registered property and tape."""
    mutants = tuple(catch.mutant for catch in report.catches)
    assert mutants == MUTANT_IDS, (
        f"catches {mutants!r} are not the registered {MUTANT_IDS!r}"
    )
    assert report.caught == len(MUTANT_IDS), (
        f"caught {report.caught} of {len(MUTANT_IDS)} mutants; "
        f"survivors {report.survivors!r}"
    )
    assert report.survivors == (), f"survivors {report.survivors!r}"
    for catch in report.catches:
        spec = BY_ID[catch.mutant]
        assert catch.tape == spec.tape, (
            f"{catch.mutant} reported tape {catch.tape}, expected {spec.tape}"
        )
        assert catch.property == spec.property, (
            f"{catch.mutant} reported property {catch.property}, "
            f"expected {spec.property}"
        )
        assert catch.caught is True, (
            f"{catch.mutant} has no {spec.property} violation on {spec.tape}"
        )


def assert_triggers(report):
    """MC2: every catch reaches its intended trigger and is not vacuous."""
    for catch in report.catches:
        assert catch.trigger_present is True, (
            f"{catch.mutant} on {catch.tape}: trigger absent"
        )
        assert catch.vacuous is False, (
            f"{catch.mutant} on {catch.tape}: tape vacuous"
        )


def assert_replay(report):
    """MC3: every catch replays identically three times.

    The three replay digests and the three replay step counts are read from
    the gate's replay runs directly, so each single-valued operand C3 names
    is asserted rather than inferred from ``replay_identical``.
    """
    for catch in report.catches:
        assert catch.replay_times == 3, (
            f"{catch.mutant} on {catch.tape}: "
            f"replayed {catch.replay_times} times"
        )
        assert catch.replay_identical is True, (
            f"{catch.mutant} on {catch.tape}: replays were not identical"
        )
        assert len(catch.digests) == 3, (
            f"{catch.mutant} on {catch.tape}: "
            f"{len(catch.digests)} replay digests"
        )
        assert len(set(catch.digests)) == 1, (
            f"{catch.mutant} on {catch.tape}: distinct replay digests"
        )
        assert len(catch.replay_steps) == 3, (
            f"{catch.mutant} on {catch.tape}: "
            f"{len(catch.replay_steps)} replay step counts"
        )
        assert len(set(catch.replay_steps)) == 1, (
            f"{catch.mutant} on {catch.tape}: distinct replay step counts "
            f"{catch.replay_steps!r}"
        )


def assert_reference_clean(report):
    """MC4: the reference has no false positives beside thirteen catches."""
    reference = report.reference
    assert reference.violations == 0, (
        f"reference raised {reference.violations} monitor violations"
    )
    assert reference.fixture_failures == 0, (
        f"reference failed {reference.fixture_failures} frozen expectations"
    )
    assert reference.ok is True, "reference gate report is not ok"
    assert report.caught == len(MUTANT_IDS), (
        f"zero reference violations beside only {report.caught} caught mutants"
    )


def assert_repeatable(first, second):
    """MC5: two independent calibrations render equal, JSON-safe reports."""
    first_payload = first.to_dict()
    second_payload = second.to_dict()
    assert first_payload == second_payload, (
        "two calibrate() calls disagreed on their to_dict() values"
    )
    rendered = json.dumps(first_payload, sort_keys=True)
    assert json.loads(rendered) == first_payload, (
        "to_dict() does not survive a JSON round trip unchanged"
    )


# ----------------------------------------------------------------------
# Submission factories
# ----------------------------------------------------------------------


class _InertInstance:
    """A submission instance whose every request yields nothing."""

    def _inert(self, *args, **kwargs):
        return iter(())

    begin = write = read = attempt_read = prepare = decide = apply = abort = (
        commit
    ) = acquire = release = park = wake = pump = recover = _inert


def inert_factory(runtime):
    """A submission factory whose instances drive no request and no event."""
    return _InertInstance


INERT_FACTORIES = {mutant_id: inert_factory for mutant_id in MUTANT_IDS}


REFERENCE_FACTORIES = {
    mutant_id: reference_instance_factory for mutant_id in MUTANT_IDS
}


_varying_ordinals = itertools.count()


class _VaryingInstance(ReferenceInstance):
    """The reference with a pump that emits construction-varying reads.

    Each construction's first pump invocation yields one to three extra
    reads whose txn names the construction ordinal, so successive executions
    produce different traces; later invocations idle.  The stub is used only
    to reconstruct MC3 and MC5, never by a normal scenario.
    """

    def __init__(self, runtime):
        super().__init__(runtime)
        self._ordinal = next(_varying_ordinals)
        self._extra_sent = False

    def pump(self):
        yield from super().pump()
        if not self._extra_sent:
            self._extra_sent = True
            for index in range(self._ordinal % 3 + 1):
                yield Read(f"varying-{self._ordinal}-{index}", "c0", "k")


def varying_factory(runtime):
    """A submission factory whose emitted event count varies per construction."""
    return lambda: _VaryingInstance(runtime)


VARYING_FACTORIES = {mutant_id: varying_factory for mutant_id in MUTANT_IDS}


# ----------------------------------------------------------------------
# The shared calibration report
# ----------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def calibration_report():
    """The calibration the scenarios read, computed once per session."""
    return calibrate()


class CalibrationContractTests(unittest.TestCase):
    def test_mc1_thirteen_of_thirteen_mutants_are_caught(self):
        assert_all_caught(calibration_report())

        control = calibrate(factories=REFERENCE_FACTORIES)
        self.assertEqual(control.caught, 0)
        self.assertEqual(control.survivors, MUTANT_IDS)
        with self.assertRaises(AssertionError):
            assert_all_caught(control)

    def test_mc2_intended_trigger_is_reached_and_not_vacuous(self):
        assert_triggers(calibration_report())

        control = calibrate(factories=INERT_FACTORIES)
        mutants = tuple(catch.mutant for catch in control.catches)
        self.assertEqual(mutants, MUTANT_IDS)
        for catch in control.catches:
            self.assertFalse(
                catch.trigger_present,
                f"{catch.mutant} on {catch.tape}: inert factory held the trigger",
            )
            self.assertTrue(
                catch.vacuous,
                f"{catch.mutant} on {catch.tape}: inert factory was not vacuous",
            )

    def test_mc3_every_catch_replays_three_of_three(self):
        assert_replay(calibration_report())

        with self.assertRaises(AssertionError):
            assert_replay(calibrate(factories=VARYING_FACTORIES))

    def test_mc4_reference_has_zero_false_positives(self):
        assert_reference_clean(calibration_report())

    def test_mc5_two_independent_runs_are_identical(self):
        assert_repeatable(calibrate(), calibrate())

        with self.assertRaises(AssertionError):
            assert_repeatable(
                calibrate(factories=VARYING_FACTORIES),
                calibrate(factories=VARYING_FACTORIES),
            )
