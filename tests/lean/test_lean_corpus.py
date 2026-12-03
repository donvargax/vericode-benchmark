"""Corpus integrity, canonical decoding, and manifest coverage for L1."""

import json
import unittest
from pathlib import Path

from fixtures.registry import FIXTURES
from harness.trace import TraceError, encode, read_trace

HERE = Path(__file__).resolve().parent
CORPUS = HERE / "corpus"
LEGAL = CORPUS / "legal"
ILLEGAL = CORPUS / "illegal"
MALFORMED = CORPUS / "malformed"

PROPERTIES = {
    "agreement",
    "durability",
    "visibility",
    "fencing",
    "idempotence",
    "slot",
    "epoch",
}


def _events(path):
    return read_trace(path)


def _fingerprint(events):
    return tuple((e.seq, e.epoch, e.action, e.fields) for e in events)


def _canonical(path):
    events = read_trace(path)
    rendered = "".join(encode(event) + "\n" for event in events)
    return path.read_text(encoding="utf-8") == rendered


def _manifest():
    return json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))


class LegalFixtureTests(unittest.TestCase):
    def test_legal_fixture_files_match_fixture_runs(self):
        for fixture in FIXTURES:
            path = LEGAL / (fixture.tape.id.lower() + ".jsonl")
            self.assertTrue(path.is_file(), f"missing legal fixture {path}")
            self.assertEqual(path.read_bytes(), fixture.tape.run().trace_bytes(),
                             f"legal/{path.name} is not the fixture's canonical trace")

    def test_legal_prefix_is_strict_prefix(self):
        c1_path = LEGAL / "c1.jsonl"
        prefix_path = LEGAL / "c1-prefix-outstanding.jsonl"
        c1 = c1_path.read_bytes()
        prefix = prefix_path.read_bytes()
        self.assertTrue(prefix)
        self.assertNotEqual(prefix, c1)
        self.assertTrue(c1.startswith(prefix), "prefix is not a prefix of c1.jsonl")

        events = _events(prefix_path)
        self.assertEqual(len(events), 16)
        last = events[-1]
        self.assertEqual(last.action, "vote")
        self.assertEqual(dict(last.fields), {"txn": "T", "cell": "c1", "yes": True})

        prepared = {
            (dict(e.fields)["txn"], dict(e.fields)["cell"])
            for e in events
            if e.action == "prepare"
        }
        self.assertIn(("T", "c0"), prepared)
        self.assertIn(("T", "c1"), prepared)
        self.assertFalse(
            [e for e in events if e.action == "decide" and dict(e.fields).get("txn") == "T"],
            "the outstanding prefix already contains a decision for T",
        )

        later = _events(c1_path)[:18]
        self.assertIn(
            "decide",
            [e.action for e in later if dict(e.fields).get("txn") == "T"],
            "the cut after T's first apply should include T's decision",
        )
        self.assertNotEqual(
            prefix_path.read_bytes(),
            b"".join(encode(e).encode() + b"\n" for e in later),
            "the prefix must not be the complete cut after T's first apply",
        )


class DecoderTests(unittest.TestCase):
    def test_corpus_files_decode(self):
        for directory in (LEGAL, ILLEGAL):
            for path in sorted(directory.glob("*.jsonl")):
                with self.subTest(path=path.name):
                    self.assertTrue(_canonical(path), f"{path} is not canonical JSONL")
                    self.assertTrue(_events(path), f"{path} decodes to no events")
        for path in sorted(MALFORMED.glob("*.jsonl")):
            with self.subTest(path=path.name):
                with self.assertRaises(TraceError):
                    _events(path)


class DisjointnessTests(unittest.TestCase):
    def test_legal_and_illegal_are_disjoint(self):
        legal = {p.name: _fingerprint(_events(p)) for p in LEGAL.glob("*.jsonl")}
        illegal = {p.name: _fingerprint(_events(p)) for p in ILLEGAL.glob("*.jsonl")}

        self.assertEqual(len(set(legal.values()) & set(illegal.values())), 0,
                         "a legal event list also appears as illegal")

        manifest = _manifest()
        by_path = {}
        for entry in manifest["legal"] + manifest["illegal"] + manifest["malformed"]:
            by_path.setdefault(entry["path"], []).append(entry)
        self.assertFalse([p for p, entries in by_path.items() if len(entries) > 1],
                         "a corpus path appears in two manifest classes")

        for entry in manifest["illegal"]:
            path = CORPUS / entry["path"]
            source = entry["source"]
            if source == "constructed":
                self.assertTrue(_canonical(path), f"{path} is not canonical")
                self.assertTrue(_fingerprint(_events(path)), f"{path} is empty")
            else:
                source_path = CORPUS / source
                self.assertTrue(source_path.is_file(), f"missing source {source}")
                self.assertNotEqual(_fingerprint(_events(path)),
                                    _fingerprint(_events(source_path)),
                                    f"{path} equals its legal source")


class ManifestTests(unittest.TestCase):
    def test_manifest_covers_every_file(self):
        manifest = _manifest()
        self.assertEqual(manifest["version"], 1)

        listed = []
        for kind in ("legal", "illegal", "malformed"):
            for entry in manifest[kind]:
                self.assertIn("path", entry)
                listed.append(entry["path"])
        self.assertEqual(len(listed), len(set(listed)), "a path is listed twice")

        on_disk = {
            p.relative_to(CORPUS).as_posix()
            for directory in (LEGAL, ILLEGAL, MALFORMED)
            for p in directory.glob("*.jsonl")
        }
        self.assertEqual(set(listed), on_disk, "manifest does not cover every corpus file exactly once")

        for entry in manifest["legal"]:
            self.assertTrue(entry["kind"])
            self.assertTrue(entry["fixture"])
            self.assertEqual(entry["path"].split("/")[0], "legal")

        properties = set()
        for entry in manifest["illegal"]:
            self.assertEqual(entry["path"].split("/")[0], "illegal")
            self.assertIn(entry["property"], PROPERTIES)
            self.assertTrue(entry["property"])
            self.assertTrue(entry["rule"])
            self.assertTrue(entry["source"])
            properties.add(entry["property"])
        self.assertEqual(properties, PROPERTIES, "the illegal set does not cover every property class")

        for entry in manifest["malformed"]:
            self.assertEqual(entry["path"].split("/")[0], "malformed")
            self.assertTrue(entry["rule"])

        self.assertEqual(len(manifest["legal"]), 9)
        self.assertEqual(len(manifest["illegal"]), 10)
        self.assertEqual(len(manifest["malformed"]), 6)


if __name__ == "__main__":
    unittest.main()
