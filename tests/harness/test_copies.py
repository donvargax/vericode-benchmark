"""Pinned contract for copies on read and the runtime's non-deduplicating apply."""

import unittest

from harness.runtime import (
    DECISION_LOG,
    ApplyMutation,
    DecideMutation,
    DecisionRecord,
    PrepareMutation,
    Runtime,
)


class CopyIsolationTests(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime(cells=["c1", "c2"], keys=["k1", "k2"], slots=1, seed=0)
        self.runtime.bind_factory(lambda: object())
        self.instance = self.runtime.attach_new()
        self._act(lambda: self.runtime.acquire("o"))
        self._act(
            lambda: self.runtime.mutate(
                "o",
                "c1",
                PrepareMutation(
                    "t1", "c1", 5, (("k1", "v1"), ("k2", "v2"))
                ),
            )
        )
        self._act(
            lambda: self.runtime.mutate(
                "o", DECISION_LOG, DecideMutation("t1", "commit", 7)
            )
        )
        self._act(lambda: self.runtime.mutate("o", "c1", ApplyMutation("t1", "c1")))

    def _act(self, call):
        self.runtime.begin_step(self.instance)
        result = call()
        self.runtime.end_step()
        return result

    def test_versions_returns_a_fresh_immutable_tuple(self):
        first = self.runtime.versions("c1", "k1")
        second = self.runtime.versions("c1", "k1")
        self.assertEqual(first, ((7, "v1"),))
        self.assertEqual(second, first)
        self.assertIs(type(first), tuple)
        self.assertIs(type(first[0]), tuple)
        self.assertIsNot(first, second)
        self.assertIsNot(first[0], second[0])

    def test_prepared_returns_a_fresh_detached_dict(self):
        first = self.runtime.prepared("c1")
        second = self.runtime.prepared("c1")
        expected = {"t1": (5, (("k1", "v1"), ("k2", "v2")))}
        self.assertEqual(first, expected)
        self.assertEqual(second, expected)
        self.assertIsNot(first, second)
        self.assertIs(type(first["t1"][1]), tuple)

        first["t1"] = (0, ())
        del first["t1"]
        self.assertEqual(self.runtime.prepared("c1"), expected)

    def test_decision_returns_a_fresh_record(self):
        first = self.runtime.decision("t1")
        second = self.runtime.decision("t1")
        self.assertEqual(first, DecisionRecord("t1", "commit", 7, 0))
        self.assertEqual(second, first)
        self.assertIsNot(first, second)
        self.assertIsNone(self.runtime.decision("absent"))

    def test_durable_templates_are_copies(self):
        prepared = self.runtime.durable_get("prepared")
        self.assertEqual(
            prepared["c1"]["t1"], (5, (("k1", "v1"), ("k2", "v2")))
        )
        prepared["c1"]["t1"] = (0, ())
        del prepared["c2"]
        self.assertEqual(
            self.runtime.prepared("c1")["t1"],
            (5, (("k1", "v1"), ("k2", "v2"))),
        )

        decisions = self.runtime.durable_get("decisions")
        self.assertEqual(decisions["t1"], DecisionRecord("t1", "commit", 7, 0))
        decisions.clear()
        self.assertEqual(
            self.runtime.decision("t1"), DecisionRecord("t1", "commit", 7, 0)
        )

        applied = self.runtime.durable_get("applied")
        expected = {("t1", "c1"): 7}
        self.assertEqual(applied, expected)
        self.assertIsNot(applied, self.runtime.durable_get("applied"))
        applied[("t1", "c1")] = 999
        self.assertEqual(self.runtime.durable_get("applied"), expected)

    def test_repeated_apply_appends_again_and_records_the_pair_once(self):
        before = self.runtime.versions("c1", "k1")
        self._act(lambda: self.runtime.mutate("o", "c1", ApplyMutation("t1", "c1")))
        after = self.runtime.versions("c1", "k1")

        self.assertEqual(before, ((7, "v1"),))
        self.assertEqual(after, ((7, "v1"), (7, "v1")))
        self.assertEqual(len(after), len(before) + 1)
        self.assertEqual(
            self.runtime.versions("c1", "k2"), ((7, "v2"), (7, "v2"))
        )

        applied = self.runtime.durable_get("applied")
        self.assertEqual(applied, {("t1", "c1"): 7})
        self.assertEqual(len(applied), 1)

        apply_events = [
            event
            for event in self.runtime.trace_events()
            if event.action == "apply"
        ]
        self.assertEqual(len(apply_events), 2)


if __name__ == "__main__":
    unittest.main()
