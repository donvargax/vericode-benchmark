"""Proof-close gate: no `sorry` or `admit` token under reference/lean."""

import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEAN = HERE.parents[1] / "reference" / "lean"
TOKEN = re.compile(r"\b(sorry|admit)\b")


class TestNoSorry(unittest.TestCase):
    def test_detector_matches_planted_tokens(self):
        # Affirmative control: the detector finds the tokens it refuses.
        self.assertIsNotNone(TOKEN.search(":= by sorry"))
        self.assertIsNotNone(TOKEN.search("  admit"))
        self.assertIsNone(TOKEN.search("admissible"))

    def test_no_sorry_or_admit(self):
        files = sorted(LEAN.rglob("*.lean"))
        self.assertTrue(files, "no Lean sources under reference/lean")
        offenders = []
        for path in files:
            text = path.read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines(), 1):
                if TOKEN.search(line):
                    rel = path.relative_to(LEAN)
                    offenders.append(f"{rel}:{number}: {line.strip()}")
        self.assertEqual(
            offenders,
            [],
            "proof-close gate: sorry/admit remains:\n" + "\n".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()
