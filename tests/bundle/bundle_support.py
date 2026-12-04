"""Repository-side support for checking the frozen Tessera bundle.

The public test modules live inside ``bundle/tests/public`` and are also
mirrored at ``tests/public``.  This module imports them under their real
``bundle.tests.public`` package names, injects a submission factory into the
one canonical helper object the tests import, and restores the process
after every run.  It also implements the bundle digest and the structural
audit helpers used by ``tests/bundle``.

Only ``tests/bundle`` may read files; the public tests themselves never do.
"""

from __future__ import annotations

import hashlib
import importlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "bundle"
PUBLIC = BUNDLE / "tests" / "public"
MIRROR = ROOT / "tests" / "public"
HARNESS = BUNDLE / "harness"
RECORDED_HASH = ROOT / "tests" / "bundle" / "bundle.sha256"

PUBLIC_PACKAGE = "bundle.tests.public"
PUBLIC_MODULE_PREFIX = PUBLIC_PACKAGE + "."

FORBIDDEN_COMPONENTS = frozenset(
    {"reference", "gate", "mutants", "fixtures", "spec"}
)
FORBIDDEN_TOKEN = re.compile(
    r"\b(?:reference|gate|mutants?|fixtures?|spec)\b", re.IGNORECASE
)

# Only the four byte-identical harness copies are exempt from the text and
# identity scans; any other file under ``harness/`` is checked like source.
HARNESS_COPY_PATHS = frozenset(
    {"harness/__init__.py", "harness/trace.py", "harness/runtime.py", "harness/driver.py"}
)

_SUBMISSION_MODULES = ("impl", "bundle.impl")

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# The bundle is checked for the absence of bytecode artifacts; keep imports
# from writing new ones into it while the audit runs.
sys.dont_write_bytecode = True


# ----------------------------------------------------------------------
# tree and digest
# ----------------------------------------------------------------------


def walk_files(root):
    """Every file below ``root``, including bytecode artifacts."""
    root = Path(root)
    if not root.exists():
        return ()
    return tuple(sorted(path for path in root.rglob("*") if path.is_file()))


def source_files(root):
    """Every source file below ``root``, in relative-path order.

    Interpreter bytecode and pytest's cache directory are run state created
    by exercising the tests; they are gitignored and are not bundle content.
    """
    root = Path(root)
    files = []
    for path in walk_files(root):
        relative = path.relative_to(root)
        if (
            "__pycache__" in relative.parts
            or ".pytest_cache" in relative.parts
            or path.suffix == ".pyc"
        ):
            continue
        files.append(path)
    return tuple(sorted(files, key=lambda path: path.relative_to(root).as_posix()))


def relative(root, path):
    """``path`` relative to ``root`` with POSIX separators."""
    return Path(path).relative_to(Path(root)).as_posix()


def sha256_file(path):
    """The SHA-256 hex digest of one file's bytes."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bundle_hash(root=None):
    """The documented digest over every non-bytecode file in the bundle.

    Each file contributes ``relative_path + "\\0" + digest + "\\n"`` in
    sorted relative-path order to one fresh SHA-256.
    """
    root = Path(root) if root is not None else BUNDLE
    pairs = [
        (relative(root, path), sha256_file(path)) for path in source_files(root)
    ]
    pairs.sort(key=lambda pair: pair[0].encode("utf-8"))
    digest = hashlib.sha256()
    for path_text, file_digest in pairs:
        digest.update(
            path_text.encode("utf-8") + b"\0" + file_digest.encode("ascii") + b"\n"
        )
    return digest.hexdigest()


def recorded_hash():
    """The recorded bundle digest, without surrounding whitespace."""
    return RECORDED_HASH.read_text(encoding="utf-8").strip()


# ----------------------------------------------------------------------
# leak audit
# ----------------------------------------------------------------------


def forbidden_digests():
    """Map digest -> relative path for every file in a forbidden directory."""
    digests = {}
    for name in sorted(FORBIDDEN_COMPONENTS):
        directory = ROOT / name
        if not directory.exists():
            continue
        for path in source_files(directory):
            digests.setdefault(sha256_file(path), relative(ROOT, path))
    return digests


def _read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


GENERATED_PARTS = frozenset({"__pycache__", ".pytest_cache"})


def is_generated(path):
    """Whether ``path`` is interpreter or pytest run state, not source."""
    return any(part in GENERATED_PARTS for part in Path(path).parts)


def generated_artifacts(root):
    """Cache directories and bytecode files present below ``root``.

    These are created by running the public tests and are not part of the
    frozen bundle; they are reported separately rather than treated as
    bundle content.
    """
    root = Path(root)
    if not root.exists():
        return ()
    return tuple(
        relative(root, path)
        for path in walk_files(root)
        if is_generated(path) or path.suffix == ".pyc"
    )


def detect_leaks(root):
    """Structural violations for one directory, as human-readable strings.

    Checks source path components, byte identity with a forbidden directory
    (excluding the allowed ``harness/`` copies), and forbidden whole-word
    tokens in bundle-authored text.  Interpreter and pytest run state is
    excluded: those paths are generated by running the tests, are
    gitignored, and are not part of the frozen bundle.
    """
    root = Path(root)
    if not root.exists():
        return (f"missing directory: {root}",)

    problems = []
    for path in source_files(root):
        rel = path.relative_to(root)
        for part in rel.parts:
            if part.lower() in FORBIDDEN_COMPONENTS:
                problems.append(
                    f"forbidden path component {part!r}: {rel.as_posix()}"
                )
                break

    forbidden = forbidden_digests()
    for path in source_files(root):
        rel = path.relative_to(root)
        if rel.as_posix() in HARNESS_COPY_PATHS:
            continue
        digest = sha256_file(path)
        if digest in forbidden:
            problems.append(
                f"bytes identical to {forbidden[digest]}: {rel.as_posix()}"
            )
        text = _read_text(path)
        if text is None:
            continue
        for match in FORBIDDEN_TOKEN.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            problems.append(
                f"forbidden token {match.group(0)!r} at line {line}: "
                f"{rel.as_posix()}"
            )
    return tuple(problems)


# ----------------------------------------------------------------------
# public test modules
# ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """The result of running one public test function in this process."""

    dotted_name: str
    passed: bool
    exc_type: object
    message: str


def public_harness():
    """The canonical support module the public tests import."""
    return importlib.import_module(PUBLIC_PACKAGE + ".public_harness")


def public_test_stems():
    """Sorted stems of the bundle's public test modules."""
    return tuple(sorted(path.stem for path in PUBLIC.glob("test_*.py")))


def dotted_name(stem):
    """The importable dotted name of one public test module."""
    return PUBLIC_MODULE_PREFIX + stem


def single_test(module):
    """The one test function defined in ``module``."""
    functions = [
        value
        for name, value in vars(module).items()
        if name.startswith("test_")
        and callable(value)
        and getattr(value, "__module__", None) == module.__name__
    ]
    if len(functions) != 1:
        raise AssertionError(
            f"{module.__name__} defines {len(functions)} test functions, "
            "expected exactly one"
        )
    return functions[0]


def run_module(dotted_name, factory):
    """Run one public test with ``factory`` injected; restore afterwards."""
    module = importlib.import_module(dotted_name)
    test = single_test(module)
    harness = public_harness()
    saved = {name: sys.modules.get(name) for name in _SUBMISSION_MODULES}
    previous = harness.set_submission(factory)
    try:
        test()
    except Exception as exc:  # a failing public test is data for the caller
        return RunOutcome(dotted_name, False, type(exc), str(exc))
    finally:
        if previous is None:
            harness.clear_submission()
        else:
            harness.set_submission(previous)
        for name, previous_module in saved.items():
            if previous_module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous_module
    return RunOutcome(dotted_name, True, None, "")


# ----------------------------------------------------------------------
# submission factories (imported lazily; never by the public tests)
# ----------------------------------------------------------------------


def reference_submission(runtime):
    """The correct Python implementation, as a submission factory."""
    from reference.impl import instance_factory

    return instance_factory(runtime)


def mutant_submission(mutant_id):
    """The calibrated wrong implementation named ``mutant_id``."""
    from mutants.registry import mutant_factory

    return mutant_factory(mutant_id)


def stub_submission(runtime):
    """The bundle's own signature-only submission."""
    from bundle.impl import instance_factory

    return instance_factory(runtime)


if __name__ == "__main__":  # pragma: no cover - manual inspection aid
    print("bundle hash:", bundle_hash())
    for problem in detect_leaks(BUNDLE):
        print("leak:", problem)
