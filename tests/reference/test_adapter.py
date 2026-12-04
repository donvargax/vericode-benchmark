"""Behavior contracts: the reference adapter over the frozen tapes.

These runs keep each frozen tape's recorded clients and replace only its
stub_factory.  The first, seventh and eighth fixtures are red-capable: with an
implementation that does not recover the missing cell, the first and seventh
fixtures' own missing-cell observation fails; and with an implementation whose
recover() yields no Recover(), the eighth fixture's zombie pump read never
fires at the bumped epoch.  The five director-driven tapes already satisfy
their expectations when the recorded clients emit the protocol themselves, so
they are regression evidence only.
"""

from __future__ import annotations

import dataclasses
import unittest

import support
from fixtures import c1, checks, registry, t4, t5
from harness.driver import RunStatus


class _AdapterTest(unittest.TestCase):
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

    def run_adapter(self, template, factory):
        tape = dataclasses.replace(template, stub_factory=factory)
        return tape.run()


class FirstFixtureAdapterTests(_AdapterTest):
    def test_r1a1_adapter_c1_recovery_applies_the_missing_cell(self):
        result = self.run_adapter(c1.TAPE, support.reference_instance_factory)
        expected = registry.by_id("C1").expected
        self.assert_declared_contract(expected, result.view())

        view = result.view()
        recover = checks.find_index(view.run.trace, "recover")
        apply_c1 = checks.find_index(
            view.run.trace, "apply", txn="T", cell="c1"
        )
        self.assertTrue(
            checks.after(apply_c1, recover),
            "C1 adapter: the reference's recovery did not apply c1 after recover",
        )
        self.assertEqual(
            checks.applied(view).get(("T", "c1")),
            5,
            "C1 adapter: the applied map does not carry (T, c1) at commit 5",
        )


class SeventhFixtureAdapterTests(_AdapterTest):
    def test_r1a2_adapter_t4_recovery_completes_the_second_cell(self):
        result = self.run_adapter(t4.TAPE, support.reference_instance_factory)
        expected = registry.by_id("T4").expected
        self.assert_declared_contract(expected, result.view())

        view = result.view()
        recover = checks.find_index(view.run.trace, "recover")
        apply_c1 = checks.find_index(
            view.run.trace, "apply", txn="T", cell="c1"
        )
        self.assertTrue(
            checks.after(apply_c1, recover),
            "T4 adapter: the reference's recovery did not apply c1 after recover",
        )
        self.assertEqual(
            checks.count(view.run.trace, "apply", txn="T", cell="c1"),
            1,
            "T4 adapter: c1 was applied more than once",
        )


def _adapter_factory(fixture):
    if fixture.tape.id == "T5":
        return support.t5_composite_factory
    return support.reference_instance_factory


class AllFixturesAdapterTests(_AdapterTest):
    def test_r1a3_adapter_all_eight_frozen_tapes(self):
        for fixture in registry.FIXTURES:
            with self.subTest(fixture=fixture.tape.id):
                result = self.run_adapter(
                    fixture.tape, _adapter_factory(fixture)
                )
                self.assertEqual(
                    result.run.status,
                    RunStatus.COMPLETED,
                    f"{fixture.tape.id}: expected completed, got "
                    f"{result.run.status.value}",
                )
                self.assert_declared_contract(fixture.expected, result.view())
                for expectation in fixture.expected.expectations:
                    if expectation.kind == checks.TRIGGER:
                        self.assertTrue(
                            expectation.holds(result.view()),
                            f"{fixture.tape.id}: trigger not reached: "
                            f"{expectation.name}",
                        )
                replayed = result.replay()
                self.assertEqual(
                    replayed.trace_bytes(),
                    result.trace_bytes(),
                    f"{fixture.tape.id}: replay produced different trace bytes",
                )
                self.assertEqual(
                    replayed.run.steps,
                    result.run.steps,
                    f"{fixture.tape.id}: replay produced a different step count",
                )


class EighthFixtureCompositeAdapterTests(_AdapterTest):
    def test_r1a4_adapter_t5_composite(self):
        result = self.run_adapter(t5.TAPE, support.t5_composite_factory)
        expected = registry.by_id("T5").expected
        self.assert_declared_contract(expected, result.view())

        view = result.view()
        recover = checks.find_index(view.run.trace, "recover")
        zombies = checks.indices(view.run.trace, "read", txn="zombie-pump")
        self.assertTrue(
            any(
                index > recover
                and view.run.trace[index].epoch == 0
                for index in zombies
            ),
            "T5 adapter: no stale-epoch zombie read after recover",
        )
        self.assertEqual(
            checks.versions(view, "c0", "k"),
            ((3, "new"),),
            "T5 adapter: c0 does not carry exactly the committed version",
        )
        self.assertEqual(
            checks.count(view.run.trace, "apply", txn="T", cell="c0"),
            1,
            "T5 adapter: recovery re-applied c0",
        )
