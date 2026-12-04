"""Contracts: the corpus validates, loads and yields the declared verdicts."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import gate_support
from gate.check import Observed, run_monitors
from gate.corpus import KINDS, PROPERTIES, load_corpus, trigger_present
from harness.trace import Event

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class CorpusLoadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = gate_support.corpus()

    def test_exactly_sixteen_entries_load(self):
        self.assertEqual(len(self.corpus.entries), 16)
        self.assertEqual(len({entry.id for entry in self.corpus.entries}), 16)

    def test_one_legal_and_one_near_miss_per_property(self):
        self.assertEqual(len(self.corpus.by_kind("legal")), 8)
        self.assertEqual(len(self.corpus.by_kind("near-miss")), 8)
        for property_id in PROPERTIES:
            for kind in KINDS:
                matches = [
                    entry
                    for entry in self.corpus.entries
                    if entry.property == property_id and entry.kind == kind
                ]
                self.assertEqual(len(matches), 1, (property_id, kind))

    def test_paths_are_confined_and_match_their_ids(self):
        for entry in self.corpus.entries:
            with self.subTest(entry=entry.id):
                expected = f"gate/corpus/{entry.kind}/{entry.id}.jsonl"
                self.assertEqual(entry.path, expected)
                self.assertNotIn("..", Path(entry.path).parts)

    def test_traces_decode_as_canonical_events(self):
        for entry in self.corpus.entries:
            with self.subTest(entry=entry.id):
                self.assertTrue(entry.events)
                self.assertTrue(all(isinstance(event, Event) for event in entry.events))
                self.assertEqual(
                    tuple(event.seq for event in entry.events),
                    tuple(range(1, len(entry.events) + 1)),
                )

    def test_every_declared_trigger_is_present_in_its_trace(self):
        for entry in self.corpus.entries:
            with self.subTest(entry=entry.id):
                self.assertTrue(entry.trigger)
                self.assertTrue(
                    trigger_present(entry.events, entry.trigger, entry.trigger_order)
                )

    def test_intended_codes_are_declared_only_by_near_misses(self):
        for entry in self.corpus.entries:
            with self.subTest(entry=entry.id):
                if entry.kind == "legal":
                    self.assertIsNone(entry.intended_code)
                else:
                    self.assertIsInstance(entry.intended_code, str)
                    self.assertTrue(entry.intended_code)

    def test_each_legal_trace_is_distinct_and_exercises_its_property(self):
        legal = self.corpus.by_kind("legal")
        self.assertEqual(len(legal), 8)
        digests = {}
        for entry in legal:
            with self.subTest(entry=entry.id):
                raw = (REPOSITORY_ROOT / entry.path).read_bytes()
                digests[entry.id] = hashlib.sha256(raw).hexdigest()
                actions = tuple(event.action for event in entry.events)
                counts = Counter(actions)
                if entry.property == "P1":
                    self.assertGreaterEqual(counts["decide"], 1)
                    self.assertGreaterEqual(counts["apply"], 1)
                elif entry.property == "P2":
                    self.assertGreaterEqual(counts["apply"], 2)
                elif entry.property == "P3":
                    self.assertGreaterEqual(counts["read_ok"], 1)
                elif entry.property == "P4":
                    self.assertGreaterEqual(counts["abort"], 1)
                    self.assertGreaterEqual(counts["prepare"], 1)
                elif entry.property == "P5":
                    self.assertGreaterEqual(counts["park"], 1)
                    self.assertGreaterEqual(counts["acquire"], 1)
                elif entry.property == "P6":
                    self.assertGreaterEqual(counts["recover"], 1)
                    recover_index = actions.index("recover")
                    self.assertTrue(
                        any(
                            event.action in {"prepare", "apply", "decide", "abort"}
                            and event.epoch >= 1
                            for event in entry.events[recover_index + 1 :]
                        ),
                        "P6 needs a post-recover mutation at the new epoch",
                    )
                elif entry.property == "P7":
                    self.assertGreaterEqual(counts["recover"], 2)
                elif entry.property == "P8":
                    self.assertGreaterEqual(counts["apply"], 2)
                    self.assertGreaterEqual(counts["read_ok"], 1)
                    self.assertTrue(
                        any(
                            event.action == "vote"
                            and dict(event.fields).get("yes") is True
                            for event in entry.events
                        )
                    )
        self.assertEqual(len(set(digests.values())), 8, digests)

    def test_p2_near_miss_records_an_acknowledged_commit(self):
        entry = self.corpus.entry("p2-acknowledged-not-durable")
        self.assertEqual(
            tuple(dict(item) for item in entry.acknowledged),
            ({"txn": "T", "decision": "commit"},),
        )
        self.assertEqual(entry.intended_code, "decision-not-acknowledged-durable")


class CorpusVerdictTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = gate_support.corpus_report()

    def test_check_corpus_accepts_every_entry(self):
        self.assertTrue(self.report.ok)
        self.assertEqual(len(self.report.entries), 16)

    def test_legal_entries_carry_zero_violations(self):
        self.assertTrue(
            any(entry.violations for entry in self.report.entries),
            "the monitor detector must find a known violation",
        )
        for entry in self.report.entries:
            if entry.kind != "legal":
                continue
            with self.subTest(entry=entry.id):
                self.assertTrue(entry.matched)
                self.assertEqual(entry.violations, ())

    def test_near_misses_carry_their_intended_code(self):
        for entry in self.report.entries:
            if entry.kind != "near-miss":
                continue
            with self.subTest(entry=entry.id):
                self.assertTrue(entry.matched)
                self.assertIn(
                    (entry.intended_code,),
                    {(violation.code,) for violation in entry.violations},
                )
                self.assertIn(
                    entry.property,
                    {violation.property for violation in entry.violations},
                )

    def test_each_legal_trace_passes_the_monitors_directly(self):
        corpus = gate_support.corpus()
        for entry in corpus.by_kind("legal"):
            with self.subTest(entry=entry.id):
                observed = Observed.from_state(
                    entry.events,
                    entry.state,
                    entry.acknowledged,
                    cells=entry.cells,
                    keys=entry.keys,
                    status=entry.status,
                )
                self.assertEqual(run_monitors(observed), ())


class CorpusValidationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        shutil.copytree(
            REPOSITORY_ROOT / "gate" / "corpus", self.root / "gate" / "corpus"
        )
        self.manifest_path = self.root / "gate" / "corpus" / "manifest.json"

    def _manifest(self):
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def _write(self, manifest):
        self.manifest_path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    def _entry(self, manifest, entry_id):
        for entry in manifest["entries"]:
            if entry["id"] == entry_id:
                return entry
        raise AssertionError(entry_id)

    def test_duplicate_ids_are_rejected(self):
        manifest = self._manifest()
        manifest["entries"][1]["id"] = manifest["entries"][0]["id"]
        self._write(manifest)
        with self.assertRaises(ValueError):
            load_corpus(self.root)

    def test_path_outside_the_corpus_is_rejected(self):
        manifest = self._manifest()
        self._entry(manifest, "p1-legal")["path"] = "../manifest.json"
        self._write(manifest)
        with self.assertRaises(ValueError):
            load_corpus(self.root)

    def test_empty_trigger_is_rejected(self):
        manifest = self._manifest()
        self._entry(manifest, "p1-legal")["trigger"] = []
        self._write(manifest)
        with self.assertRaises(ValueError):
            load_corpus(self.root)

    def test_an_absent_declared_trigger_is_rejected(self):
        manifest = self._manifest()
        self._entry(manifest, "p5-legal")["trigger"] = [{"action": "recover"}]
        self._write(manifest)
        with self.assertRaises(ValueError):
            load_corpus(self.root)

    def test_an_unordered_trigger_pair_is_rejected(self):
        manifest = self._manifest()
        self._entry(manifest, "p1-conflicting-decision")["trigger_order"] = [[1, 0]]
        self._write(manifest)
        with self.assertRaises(ValueError):
            load_corpus(self.root)

    def test_legal_entry_with_an_intended_code_is_rejected(self):
        manifest = self._manifest()
        self._entry(manifest, "p1-legal")["intended_code"] = "conflicting-decision"
        self._write(manifest)
        with self.assertRaises(ValueError):
            load_corpus(self.root)

    def test_near_miss_without_an_intended_code_is_rejected(self):
        manifest = self._manifest()
        self._entry(manifest, "p1-conflicting-decision")["intended_code"] = None
        self._write(manifest)
        with self.assertRaises(ValueError):
            load_corpus(self.root)
