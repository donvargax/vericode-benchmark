"""Pinned contract for step framing, mutation targets and apply admissibility."""

import unittest

from harness.runtime import (
    DECISION_LOG,
    AbortMutation,
    ApplyMutation,
    DecideMutation,
    MutationError,
    PrepareMutation,
    Runtime,
    SlotError,
    StepError,
)
from harness.trace import TraceError


class FramingTests(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime(cells=["c1", "c2"], keys=["k1"], slots=2, seed=0)
        self.runtime.bind_factory(lambda: object())
        self.instance = self.runtime.attach_new()

    def _act(self, call):
        self.runtime.begin_step(self.instance)
        result = call()
        event = self.runtime.end_step()
        return result, event

    def _hold(self, owner="o"):
        self._act(lambda: self.runtime.acquire(owner))

    def _discard_empty_step(self):
        with self.assertRaises(StepError):
            self.runtime.end_step()

    def test_mutation_without_a_held_slot_raises_slot_error(self):
        self.runtime.begin_step(self.instance)
        with self.assertRaises(SlotError):
            self.runtime.mutate(
                "nobody", "c1", PrepareMutation("t1", "c1", 1, (("k1", "v1"),))
            )
        self._discard_empty_step()
        self.assertEqual(self.runtime.trace_events(), ())

    def test_emitting_primitives_outside_a_step_raise_step_error(self):
        runtime = self.runtime
        with self.assertRaises(StepError):
            runtime.acquire("o")
        with self.assertRaises(StepError):
            runtime.release("o")
        with self.assertRaises(StepError):
            runtime.emit("begin", txn="t1", ts=1)
        with self.assertRaises(StepError):
            runtime.mutate("o", "c1", PrepareMutation("t1", "c1", 1, (("k1", "v1"),)))
        with self.assertRaises(StepError):
            runtime.park("reason")
        with self.assertRaises(StepError):
            runtime.wake("t1")
        with self.assertRaises(StepError):
            runtime.crash()
        with self.assertRaises(StepError):
            runtime.recover()
        self.assertEqual(runtime.trace_events(), ())

    def test_a_second_event_in_one_step_raises_and_emits_nothing(self):
        runtime = self.runtime
        runtime.begin_step(self.instance)
        runtime.emit("begin", txn="t1", ts=1)
        emitted = len(runtime.trace_events())
        with self.assertRaises(StepError):
            runtime.emit("read", txn="t1", cell="c1", key="k1")
        with self.assertRaises(StepError):
            runtime.acquire("o")
        with self.assertRaises(StepError):
            runtime.mutate("o", "c1", PrepareMutation("t1", "c1", 1, (("k1", "v1"),)))
        self.assertEqual(len(runtime.trace_events()), emitted)
        event = runtime.end_step()
        self.assertEqual(event.action, "begin")

    def test_end_step_with_zero_events_raises_step_error(self):
        runtime = self.runtime
        before = runtime.steps()
        runtime.begin_step(self.instance)
        with self.assertRaises(StepError):
            runtime.end_step()
        self.assertEqual(runtime.steps(), before)
        with self.assertRaises(StepError):
            runtime.end_step()

    def test_decide_requires_the_decision_log_target(self):
        self._hold("o")
        self.runtime.begin_step(self.instance)
        with self.assertRaises(MutationError):
            self.runtime.mutate(
                "o", "c1", DecideMutation("t1", "commit", 4)
            )
        self._discard_empty_step()

    def test_prepare_requires_a_configured_cell_target(self):
        self._hold("o")
        self.runtime.begin_step(self.instance)
        with self.assertRaises(MutationError):
            self.runtime.mutate(
                "o",
                DECISION_LOG,
                PrepareMutation("t1", "c1", 1, (("k1", "v1"),)),
            )
        self._discard_empty_step()

    def test_abort_requires_a_configured_cell_target(self):
        runtime = self.runtime
        self._hold("o")
        before = runtime.trace_events()
        runtime.begin_step(self.instance)
        with self.assertRaises(MutationError):
            runtime.mutate("o", "not-a-cell", AbortMutation("t1"))
        self._discard_empty_step()
        self.assertEqual(runtime.trace_events(), before)
        self.assertIsNone(runtime.decision("t1"))

    def test_prepare_rejects_a_cell_that_differs_from_its_target(self):
        runtime = self.runtime
        self._hold("o")
        before = runtime.trace_events()
        runtime.begin_step(self.instance)
        with self.assertRaises(MutationError):
            runtime.mutate(
                "o",
                "c1",
                PrepareMutation("t1", "c2", 1, (("k1", "v1"),)),
            )
        self._discard_empty_step()
        self.assertEqual(runtime.trace_events(), before)

    def test_apply_rejects_a_cell_that_differs_from_its_target(self):
        runtime = self.runtime
        self._hold("o")
        # c1 is admissible for t1, so only the cell-vs-target check can refuse.
        self._act(
            lambda: runtime.mutate(
                "o", "c1", PrepareMutation("t1", "c1", 2, (("k1", "v1"),))
            )
        )
        self._act(
            lambda: runtime.mutate(
                "o", DECISION_LOG, DecideMutation("t1", "commit", 4)
            )
        )
        before = runtime.trace_events()
        runtime.begin_step(self.instance)
        with self.assertRaises(MutationError):
            runtime.mutate("o", "c1", ApplyMutation("t1", "c2"))
        self._discard_empty_step()
        self.assertEqual(runtime.trace_events(), before)
        self.assertEqual(runtime.versions("c1", "k1"), ())

    def test_apply_without_a_commit_decision_raises_mutation_error(self):
        runtime = self.runtime
        self._hold("o")
        # A durable prepared record exists, so only the decision check can refuse.
        self._act(
            lambda: runtime.mutate(
                "o", "c1", PrepareMutation("t9", "c1", 2, (("k1", "v9"),))
            )
        )

        runtime.begin_step(self.instance)
        with self.assertRaises(MutationError):
            runtime.mutate("o", "c1", ApplyMutation("t9", "c1"))
        self._discard_empty_step()

        # An abort decision is not a commit decision either.
        self._act(
            lambda: runtime.mutate(
                "o", DECISION_LOG, DecideMutation("t8", "abort", 5)
            )
        )
        self._act(
            lambda: runtime.mutate(
                "o", "c1", PrepareMutation("t8", "c1", 2, (("k1", "v8"),))
            )
        )
        runtime.begin_step(self.instance)
        with self.assertRaises(MutationError):
            runtime.mutate("o", "c1", ApplyMutation("t8", "c1"))
        self._discard_empty_step()

    def test_apply_changes_only_its_named_cell(self):
        runtime = self.runtime
        self._hold("o")
        self._act(
            lambda: runtime.mutate(
                "o", "c1", PrepareMutation("t1", "c1", 2, (("k1", "v1"),))
            )
        )
        self._act(
            lambda: runtime.mutate(
                "o", DECISION_LOG, DecideMutation("t1", "commit", 4)
            )
        )
        self._act(lambda: runtime.mutate("o", "c1", ApplyMutation("t1", "c1")))

        self.assertEqual(runtime.versions("c1", "k1"), ((4, "v1"),))
        self.assertEqual(runtime.versions("c2", "k1"), ())

    def test_emit_cannot_forge_mutation_derived_actions(self):
        runtime = self.runtime
        runtime.begin_step(self.instance)
        with self.assertRaises(TraceError):
            runtime.emit("decide", txn="t1", decision="commit", cts=4)
        for action in (
            "prepare",
            "apply",
            "abort",
            "acquire",
            "release",
            "park",
            "wake",
            "crash",
            "recover",
        ):
            with self.assertRaises(TraceError):
                runtime.emit(action)
        self.assertEqual(runtime.trace_events(), ())
        self._discard_empty_step()


if __name__ == "__main__":
    unittest.main()
