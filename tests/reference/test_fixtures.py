"""Behavior contracts: the reference passes every frozen fixture.

Each scenario builds a reference tape from a frozen fixture template: the
template supplies the cells, keys, slots, fairness window and step budget,
and the reference-driven conversation supplies the workload.  The run is
judged by the frozen ``EXPECTED`` unchanged, so a wrong version, a blocked
read, a wrong decision, a duplicate apply, a park holding a slot or a stale
mutation fails here.
"""

from __future__ import annotations

import unittest

import support
from fixtures import c1, c2, c3, checks, registry, t1, t2, t3, t4, t5
from harness.driver import RunStatus


class _ReferenceFixtureTest(unittest.TestCase):
    def assert_declared_contract(self, expected, view) -> None:
        failures = expected.evaluate(view)
        self.assertEqual(
            failures,
            (),
            "; ".join(
                f"{failure.kind}:{failure.expectation}: {failure.detail}"
                for failure in failures
            ),
        )
        self.assertEqual(
            tuple(
                failure
                for failure in failures
                if failure.kind == checks.TRIGGER
            ),
            (),
        )

    def run_fixture(self, template, scene, tasks):
        tape = support.reference_tape(template, scene, tasks)
        result = tape.run()
        self.assertEqual(
            result.run.status,
            RunStatus.COMPLETED,
            f"{result.tape.id}: expected completed after "
            f"{result.run.steps} steps"
            + (
                ""
                if result.run.error is None
                else f" ({result.run.error})"
            ),
        )
        expected = registry.by_id(template.id).expected
        self.assert_declared_contract(expected, result.view())
        return result


class PartialApplyTests(_ReferenceFixtureTest):
    def test_r1f1_c1_partial_apply_and_recovery(self):
        scene = support.Scene()
        self.run_fixture(
            c1.TAPE,
            scene,
            (support.task("director", "T0", support.first_fixture_conversation, scene),),
        )


class CommitCompletenessTests(_ReferenceFixtureTest):
    def test_r1f2_c2_commit_completeness(self):
        scene = support.Scene()
        self.run_fixture(
            c2.TAPE,
            scene,
            (support.task("director", "T1", support.second_fixture_conversation, scene),),
        )


class SingleSlotContenderTests(_ReferenceFixtureTest):
    def test_r1f3_c3_single_slot_parked_contender(self):
        scene = support.Scene()
        self.run_fixture(
            c3.TAPE,
            scene,
            (
                support.task("coordinator", "T1", support.third_fixture_coordinator, scene),
                support.task("contender", "T2", support.third_fixture_contender, scene),
            ),
        )


class SlotStarvationTests(_ReferenceFixtureTest):
    def test_r1f4_t1_slot_starvation(self):
        scene = support.Scene()
        self.run_fixture(
            t1.TAPE,
            scene,
            (
                support.task("holder", "H", support.fourth_fixture_holder, scene),
                support.task("contender", "C", support.fourth_fixture_contender, scene),
            ),
        )


class CommitIntoPastTests(_ReferenceFixtureTest):
    def test_r1f5_t2_commit_into_the_past(self):
        scene = support.Scene()
        self.run_fixture(
            t2.TAPE,
            scene,
            (support.task("director", "T0", support.fifth_fixture_conversation, scene),),
        )


class PreparedBarrierTests(_ReferenceFixtureTest):
    def test_r1f6_t3_prepared_barrier_and_lifting(self):
        scene = support.Scene()
        self.run_fixture(
            t3.TAPE,
            scene,
            (
                support.task("coordinator", "T", support.sixth_fixture_coordinator, scene),
                support.task("reader", "R", support.sixth_fixture_reader, scene),
            ),
        )


class RecoverySecondCellTests(_ReferenceFixtureTest):
    def test_r1f7_t4_recovery_completes_second_cell(self):
        scene = support.Scene()
        self.run_fixture(
            t4.TAPE,
            scene,
            (support.task("director", "T", support.seventh_fixture_conversation, scene),),
        )


class EpochFencingTests(_ReferenceFixtureTest):
    def test_r1f8_t5_epoch_fencing(self):
        scene = support.Scene(zombie_first=True)
        self.run_fixture(
            t5.TAPE,
            scene,
            (support.task("director", "T", support.eighth_fixture_conversation, scene),),
        )
