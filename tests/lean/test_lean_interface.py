"""Fixed statement block, hash, source match, and pin policy for L1."""

import hashlib
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEAN = HERE.parents[1] / "reference" / "lean"
INTERFACE = LEAN / "INTERFACE.md"

BEGIN = "<!-- statement-block:begin -->"
END = "<!-- statement-block:end -->"

SUPPORTING_NAMES = (
    "State", "Event", "init", "At", "Before", "Decides", "readTsAt",
    "ResolvedBefore", "IsMutation", "epochAt", "SeqOk", "Run", "Complete",
    "CompleteWithin", "ResolutionSignal", "Resolved",
)

MODULE_BY_DECLARATION = {
    "check": "Tessera/Model.lean",
    "decision_agreement": "Tessera/Inv.lean",
    "durability": "Tessera/Inv.lean",
    "visibility_barrier": "Tessera/Inv.lean",
    "fencing": "Tessera/Inv.lean",
    "apply_idempotent": "Tessera/Inv.lean",
    "completed_scenario_progress": "Tessera/Progress.lean",
    "check_sound": "Tessera/Validator.lean",
    "decodeLine": "Tessera/Decode.lean",
    "decodeTrace": "Tessera/Decode.lean",
    "main": "Main.lean",
}


def _blocks(text):
    return re.findall(r"```lean\n(.*?)\n```", text, re.S)


def _hashed_block(text):
    begin = text.index(BEGIN)
    end = text.index(END)
    region = text[begin + len(BEGIN):end]
    blocks = _blocks(region)
    if len(blocks) != 1:
        raise AssertionError("the statement region must hold exactly one fenced lean block")
    return blocks[0]


def _normalize(text):
    return " ".join(text.split())


def _declaration_name(declaration):
    match = re.match(r"(?:theorem|def)\s+([A-Za-z_][A-Za-z0-9_']*)", declaration)
    return match.group(1) if match else None


def _declarations(block):
    declarations = []
    current = []
    for line in block.splitlines():
        if line.startswith(("theorem ", "def ")) and current:
            declarations.append("\n".join(current))
            current = [line]
        else:
            current.append(line)
    if current:
        declarations.append("\n".join(current))
    return [declaration.strip() for declaration in declarations if declaration.strip()]


class StatementBlockTests(unittest.TestCase):
    def setUp(self):
        self.text = INTERFACE.read_text(encoding="utf-8")
        self.block = _hashed_block(self.text)

    def test_statement_block_hash(self):
        body = (self.block + "\n").encode("utf-8")
        recorded = re.search(r"^SHA-256: ([0-9a-f]{64})$", self.text, re.M)
        self.assertIsNotNone(recorded, "missing SHA-256 line")
        self.assertEqual(hashlib.sha256(body).hexdigest(), recorded.group(1))

    def test_statement_text_in_sources(self):
        declarations = _declarations(self.block)
        self.assertTrue(declarations)
        for declaration in declarations:
            name = _declaration_name(declaration)
            self.assertIsNotNone(name, f"unexpected block element: {declaration[:40]}")
            module = MODULE_BY_DECLARATION.get(name)
            self.assertIsNotNone(module, f"no recorded module for {name}")
            source = (LEAN / module).read_text(encoding="utf-8")
            self.assertIn(_normalize(declaration), _normalize(source),
                          f"{name} is not stated in {module}")

    def test_supporting_signatures_present(self):
        blocks = _blocks(self.text[self.text.index(END):])
        self.assertEqual(len(blocks), 1, "missing supporting-signature block")
        supporting = blocks[0]
        for name in SUPPORTING_NAMES:
            self.assertRegex(supporting, rf"\b{re.escape(name)}\b")


class PinPolicyTests(unittest.TestCase):
    def test_no_toolchain_pin_or_mathlib(self):
        self.assertFalse((LEAN / "lean-toolchain").exists(),
                         "a lean-toolchain file would pin the toolchain outside flake.nix")
        lakefile = (LEAN / "lakefile.toml").read_text(encoding="utf-8")
        lowered = lakefile.lower()
        self.assertNotIn("mathlib", lowered)
        self.assertNotIn("lean-toolchain", lowered)
        self.assertIsNone(re.search(r"^\s*version\s*=", lakefile, re.M),
                          "the lakefile must not pin a version")
        self.assertIsNone(re.search(r"^\s*rev\s*=", lakefile, re.M),
                          "the lakefile must not pin a dependency revision")


if __name__ == "__main__":
    unittest.main()
