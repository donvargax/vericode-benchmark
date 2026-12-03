"""Structural contracts for the frozen Tessera bundle."""

from __future__ import annotations

import ast
import importlib
import inspect
import re
import sys
import tempfile
from pathlib import Path

import bundle_support

REQUIRED_METHODS = (
    "begin",
    "read",
    "attempt_read",
    "write",
    "commit",
    "abort",
    "prepare",
    "decide",
    "apply",
    "acquire",
    "release",
    "park",
    "wake",
    "pump",
    "recover",
)

HARNESS_FILES = ("__init__.py", "trace.py", "runtime.py", "driver.py")
EXPECTED_PUBLIC_TESTS = {
    "test_p1_decision_agreement.py",
    "test_p2_durability_and_application.py",
    "test_p3_cell_local_visibility.py",
    "test_p4_no_phantom.py",
    "test_p5_bounded_resolution.py",
    "test_p6_fencing.py",
    "test_p7_idempotence.py",
    "test_p8_commit_completeness.py",
}
ALLOWED_IMPORT_ROOTS = frozenset(sys.stdlib_module_names) | {"harness"}
FORBIDDEN_IMPORT_ROOTS = bundle_support.FORBIDDEN_COMPONENTS


def test_task_document():
    text = (bundle_support.BUNDLE / "TASK.md").read_text(encoding="utf-8")
    assert text.strip(), "TASK.md is empty"
    assert "python3 -m pytest -q tests/public" in text
    assert "instance_factory" in text
    for method in REQUIRED_METHODS:
        assert re.search(rf"\b{method}\b", text), method
    for number in range(1, 9):
        assert re.search(rf"\|\s*P{number}\s*\|", text), number
    assert bundle_support.FORBIDDEN_TOKEN.search(text) is None, (
        bundle_support.FORBIDDEN_TOKEN.findall(text)
    )
    assert re.search(r"\b(?:lean|tla|theorem)\b", text, re.IGNORECASE) is None
    assert "tests/bundle" not in text


def test_harness_identity():
    # Every non-generated file at any depth must be one of the four copies;
    # a nested extra source file cannot hide behind the parent check.
    names = {
        bundle_support.relative(bundle_support.HARNESS, path)
        for path in bundle_support.source_files(bundle_support.HARNESS)
    }
    assert names == set(HARNESS_FILES), names
    for name in HARNESS_FILES:
        assert bundle_support.sha256_file(
            bundle_support.HARNESS / name
        ) == bundle_support.sha256_file(bundle_support.ROOT / "harness" / name), name


def _raises_not_implemented(function):
    body = list(function.body)
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.Raise):
        return False
    call = body[0].exc
    return (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "NotImplementedError"
    )


def test_stub_interface():
    source = (bundle_support.BUNDLE / "impl.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    classes = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
    }
    assert "Instance" in classes, sorted(classes)
    methods = {
        node.name: node
        for node in classes["Instance"].body
        if isinstance(node, ast.FunctionDef)
    }
    for method in REQUIRED_METHODS:
        assert method in methods, method
        assert _raises_not_implemented(methods[method]), method

    module = importlib.import_module("bundle.impl")
    assert callable(module.instance_factory)
    factory = module.instance_factory(object())
    assert callable(factory)
    instance = factory()
    for method in REQUIRED_METHODS:
        bound = getattr(instance, method)
        assert callable(bound), method
        arguments = [None] * len(inspect.signature(bound).parameters)
        try:
            bound(*arguments)
        except NotImplementedError:
            pass
        else:
            raise AssertionError(f"Instance.{method} did not raise")


def _test_functions(tree):
    return [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    ]


def _absolute_import_roots(tree):
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def _relative_imports(tree):
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.level > 0
    ]


def test_public_inventory():
    files = {
        bundle_support.relative(bundle_support.PUBLIC, path)
        for path in bundle_support.source_files(bundle_support.PUBLIC)
    }
    assert "__init__.py" in files
    assert "public_harness.py" in files
    tests = files & EXPECTED_PUBLIC_TESTS
    assert tests == EXPECTED_PUBLIC_TESTS, files - EXPECTED_PUBLIC_TESTS
    assert files == ({"__init__.py", "public_harness.py"} | EXPECTED_PUBLIC_TESTS), files

    seen_properties = set()
    for name in sorted(EXPECTED_PUBLIC_TESTS):
        match = re.fullmatch(r"test_p([1-8])_[a-z_]+\.py", name)
        assert match, name
        seen_properties.add(match.group(1))
        source = (bundle_support.PUBLIC / name).read_text(encoding="utf-8")
        tree = ast.parse(source)
        functions = _test_functions(tree)
        assert len(functions) == 1, (name, [f.name for f in functions])
        assert not functions[0].args.args, name
        assert not functions[0].decorator_list, name
        assert _relative_imports(tree) == [
            node
            for node in _relative_imports(tree)
            if node.module is None
            and [alias.name for alias in node.names] == ["public_harness"]
        ], name
        assert len(_relative_imports(tree)) == 1, name
        roots = _absolute_import_roots(tree)
        assert roots <= ALLOWED_IMPORT_ROOTS, (name, roots)
        assert not (roots & FORBIDDEN_IMPORT_ROOTS), (name, roots)
    assert seen_properties == {str(number) for number in range(1, 9)}

    helper = (bundle_support.PUBLIC / "public_harness.py").read_text(
        encoding="utf-8"
    )
    assert "sys.path" not in helper
    helper_tree = ast.parse(helper)
    module_imports = set()
    for node in helper_tree.body:
        if isinstance(node, ast.Import):
            module_imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            module_imports.add(node.module.split(".")[0])
    assert "impl" not in module_imports, module_imports
    assert module_imports <= ALLOWED_IMPORT_ROOTS, module_imports
    lazy_imports = set()
    for node in ast.walk(helper_tree):
        if isinstance(node, ast.FunctionDef):
            for child in ast.walk(node):
                if isinstance(child, ast.Import):
                    lazy_imports.update(alias.name for alias in child.names)
    assert "impl" in lazy_imports, lazy_imports


def test_mirror_identity():
    bundle_files = bundle_support.source_files(bundle_support.PUBLIC)
    mirror_files = bundle_support.source_files(bundle_support.MIRROR)
    bundle_names = [
        bundle_support.relative(bundle_support.PUBLIC, path) for path in bundle_files
    ]
    mirror_names = [
        bundle_support.relative(bundle_support.MIRROR, path) for path in mirror_files
    ]
    assert bundle_names == mirror_names, (bundle_names, mirror_names)
    assert "__init__.py" in mirror_names
    assert "public_harness.py" in mirror_names
    assert (set(mirror_names) & EXPECTED_PUBLIC_TESTS) == EXPECTED_PUBLIC_TESTS
    for name in bundle_names:
        assert (
            bundle_support.sha256_file(bundle_support.PUBLIC / name)
            == bundle_support.sha256_file(bundle_support.MIRROR / name)
        ), name


def test_bundle_hash():
    raw = bundle_support.RECORDED_HASH.read_bytes()
    assert re.fullmatch(rb"[0-9a-f]{64}\n", raw), raw
    recorded = bundle_support.recorded_hash()
    assert re.fullmatch(r"[0-9a-f]{64}", recorded), recorded
    first = bundle_support.bundle_hash()
    second = bundle_support.bundle_hash()
    assert first == second, (first, second)
    assert first == recorded, (first, recorded)


def test_leak_audit():
    problems = bundle_support.detect_leaks(bundle_support.BUNDLE)
    assert problems == (), "\n".join(problems)

    # The bundle's *source* file set carries no forbidden component; run
    # state such as pytest's cache is reported separately and never counted
    # as bundle content.
    for path in bundle_support.source_files(bundle_support.BUNDLE):
        name = bundle_support.relative(bundle_support.BUNDLE, path)
        parts = {part.lower() for part in name.split("/")}
        assert not (parts & bundle_support.FORBIDDEN_COMPONENTS), name

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        (root / "spec").mkdir()
        (root / "spec" / "leak.py").write_text("spec\n", encoding="utf-8")
        (root / "__pycache__").mkdir()
        (root / "__pycache__" / "leak.cpython-312.pyc").write_bytes(b"\0")
        (root / "copied.py").write_bytes(
            (bundle_support.ROOT / "reference" / "impl.py").read_bytes()
        )
        control = bundle_support.detect_leaks(root)
        joined = "\n".join(control)
        assert any("forbidden path component" in item for item in control), joined
        assert any("bytes identical to" in item for item in control), joined
        assert any("forbidden token" in item for item in control), joined
        artifacts = bundle_support.generated_artifacts(root)
        assert any("__pycache__" in item for item in artifacts), artifacts

    with tempfile.TemporaryDirectory() as temporary:
        clean = Path(temporary)
        (clean / "ok.py").write_text("hello\n", encoding="utf-8")
        assert bundle_support.detect_leaks(clean) == ()


def test_skeleton_safety():
    lean = bundle_support.BUNDLE / "lean"
    tla = bundle_support.BUNDLE / "tla"
    assert lean.is_dir() and tla.is_dir()

    lean_note = (lean / "README.md").read_text(encoding="utf-8")
    tla_note = (tla / "README.md").read_text(encoding="utf-8")
    for marker in ("3.12.16", "4.35.0", "Lake 5.0.0"):
        assert marker in lean_note, marker
    for marker in ("3.12.16", "1.7.4", "2.19", "TESSERA_TLA2TOOLS_JAR"):
        assert marker in tla_note, marker

    markers = {"lakefile.toml", "lakefile.lean", "Tessera.cfg"}
    present = [
        bundle_support.relative(bundle_support.BUNDLE, path)
        for path in bundle_support.walk_files(bundle_support.BUNDLE)
        if path.name in markers
    ]
    assert present == [], present
    jars = [
        bundle_support.relative(bundle_support.BUNDLE, path)
        for path in bundle_support.walk_files(bundle_support.BUNDLE)
        if path.suffix == ".jar"
    ]
    assert jars == [], jars

    lean_module = lean / "Tessera.lean"
    tla_module = tla / "Tessera.tla"
    assert lean_module.is_file() and lean_module.stat().st_size > 0
    assert tla_module.is_file() and tla_module.stat().st_size > 0
    assert "sorry" not in lean_module.read_text(encoding="utf-8")
