"""Contracts for the eight public tests: green, discriminating, stub-red."""

from __future__ import annotations

import bundle_support

# Pairs observed failing at the public test's own assertion.  P4 has no
# intended primary pair; its row is retained as an observed control.
PINNED = {
    "test_p1_decision_agreement": ("m6",),
    "test_p2_durability_and_application": ("m4", "m9", "m13"),
    "test_p3_cell_local_visibility": ("m1", "m7"),
    "test_p5_bounded_resolution": ("m2", "m3", "m8"),
    "test_p6_fencing": ("m5",),
    "test_p7_idempotence": ("m10",),
    "test_p8_commit_completeness": ("m11", "m12"),
}

# Every mutant that failed each public test at its own assertion, observed
# by running all thirteen mutants against all eight tests.
OBSERVED_RED = {
    "test_p1_decision_agreement": frozenset({"m6", "m8", "m11", "m13"}),
    "test_p2_durability_and_application": frozenset(
        {"m4", "m8", "m9", "m10", "m11", "m13"}
    ),
    "test_p3_cell_local_visibility": frozenset({"m1", "m7", "m8", "m11", "m13"}),
    "test_p4_no_phantom": frozenset({"m7", "m8", "m11", "m13"}),
    "test_p5_bounded_resolution": frozenset(
        {"m1", "m2", "m3", "m4", "m7", "m8", "m9", "m11", "m13"}
    ),
    "test_p6_fencing": frozenset({"m5", "m8", "m10", "m11"}),
    "test_p7_idempotence": frozenset({"m5", "m8", "m10"}),
    "test_p8_commit_completeness": frozenset({"m8", "m11", "m12", "m13"}),
}


def test_reference_green():
    stems = bundle_support.public_test_stems()
    assert len(stems) == 8, stems
    for stem in stems:
        outcome = bundle_support.run_module(
            bundle_support.dotted_name(stem),
            bundle_support.reference_submission,
        )
        assert outcome.passed, (
            f"{stem}: {outcome.exc_type.__name__}: {outcome.message}"
        )


def test_mutant_discrimination():
    caught = set()
    for stem, mutant_ids in PINNED.items():
        dotted = bundle_support.dotted_name(stem)
        for mutant_id in mutant_ids:
            outcome = bundle_support.run_module(
                dotted, bundle_support.mutant_submission(mutant_id)
            )
            assert not outcome.passed, (
                f"{stem} passed against {mutant_id}"
            )
            assert outcome.exc_type is not None, (stem, mutant_id)
            assert issubclass(outcome.exc_type, AssertionError), (
                f"{stem} against {mutant_id} failed with "
                f"{outcome.exc_type.__name__}: {outcome.message}"
            )
            caught.add(mutant_id)
    assert len(caught) >= 8, sorted(caught)

    from mutants.registry import MUTANT_IDS

    observed = {}
    for stem in bundle_support.public_test_stems():
        dotted = bundle_support.dotted_name(stem)
        red = set()
        for mutant_id in MUTANT_IDS:
            outcome = bundle_support.run_module(
                dotted, bundle_support.mutant_submission(mutant_id)
            )
            if outcome.passed:
                continue
            assert outcome.exc_type is not None, (stem, mutant_id)
            assert issubclass(outcome.exc_type, AssertionError), (
                f"{stem} against {mutant_id} failed with "
                f"{outcome.exc_type.__name__}: {outcome.message}"
            )
            red.add(mutant_id)
        observed[stem] = frozenset(red)
    assert observed == OBSERVED_RED, {
        stem: (observed.get(stem), expected)
        for stem, expected in OBSERVED_RED.items()
        if observed.get(stem) != expected
    }


# The delivered stub raises from inside the client conversation.  The
# driver's task-turn boundary catches only StopIteration and dispatch-time
# failures, so this exception escapes ``run``.
STUB_RED_TYPES = (NotImplementedError,)


def test_stub_baseline():
    stems = bundle_support.public_test_stems()
    assert len(stems) == 8, stems
    for stem in stems:
        outcome = bundle_support.run_module(
            bundle_support.dotted_name(stem), bundle_support.stub_submission
        )
        assert not outcome.passed, f"{stem} passed against the stub"
        assert outcome.exc_type in STUB_RED_TYPES, (
            f"{stem}: {outcome.exc_type.__name__}: {outcome.message}"
        )
        assert "is not implemented" in outcome.message, outcome.message
