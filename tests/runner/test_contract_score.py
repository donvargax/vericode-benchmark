"""Contract for the score CLI: refusal until a verified freeze, post-score mutation."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from conftest import BUNDLE, RECORDED, ROOT, STUB_SCORER
from runner import run as run_module


def _cli(*arguments, cwd=ROOT):
    return subprocess.run(
        [sys.executable, "-m", "runner", *arguments],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        check=False,
    )


def _score(run_root, argv):
    return _cli(
        "score",
        "--run-root",
        str(run_root),
        "--arm",
        "stub",
        "--rep",
        "0",
        "--",
        *argv,
    )


def _freeze(run_root):
    return _cli(
        "freeze",
        "--run-root",
        str(run_root),
        "--arm",
        "stub",
        "--rep",
        "0",
    )


def _scorer(marker):
    return [sys.executable, str(STUB_SCORER), "--marker", str(marker)]


def test_score_refuses_until_frozen_and_reports_post_mutation(tmp_path):
    paths = run_module.new_run(tmp_path / "root", "stub", 0)
    run_module.prepare_run(paths, BUNDLE, RECORDED)
    run_root = tmp_path / "root"

    marker = paths.run_dir / "scorer-marker.txt"
    completed = _score(run_root, _scorer(marker))
    assert completed.returncode == 3
    assert "runner: evidence failure" in completed.stderr
    assert "freeze" in completed.stderr and "missing" in completed.stderr
    assert not marker.exists()
    assert not paths.gate_json.exists()

    frozen = run_module.freeze_run(paths)
    completed = _score(run_root, _scorer(marker))
    assert completed.returncode == 0
    gate = json.loads(paths.gate_json.read_text())
    assert gate["frozen_digest"] == frozen.digest
    assert marker.is_file()

    late = paths.workspace / "late.txt"
    late.write_text("added after the freeze\n", encoding="utf-8")
    marker_late = paths.run_dir / "scorer-marker-late.txt"
    completed = _score(run_root, _scorer(marker_late))
    assert completed.returncode == 3
    assert "runner: evidence failure" in completed.stderr
    assert not marker_late.exists()
    late.unlink()

    runtime = paths.workspace / "harness" / "runtime.py"
    original = runtime.read_bytes()
    runtime.write_bytes(original + b"\n# arm edit\n")
    run_module.freeze_run(paths)
    marker_harness = paths.run_dir / "scorer-marker-harness.txt"
    completed = _score(run_root, _scorer(marker_harness))
    assert completed.returncode == 3
    assert "harness delta present" in completed.stderr
    assert not marker_harness.exists()

    runtime.write_bytes(original)
    run_module.freeze_run(paths)
    marker_mutate = paths.run_dir / "scorer-marker-mutate.txt"
    completed = _score(run_root, _scorer(marker_mutate) + ["--mutate"])
    assert completed.returncode == 3
    assert json.loads(paths.gate_json.read_text())["post_score_mutated"] is True

    symlink_paths = run_module.new_run(tmp_path / "symlink-root", "stub", 0)
    run_module.prepare_run(symlink_paths, BUNDLE, RECORDED)
    (symlink_paths.workspace / "escape").symlink_to("../../reference")
    completed = _freeze(tmp_path / "symlink-root")
    assert completed.returncode == 3
    assert not symlink_paths.freeze_json.exists()
    assert not symlink_paths.manifest_jsonl.exists()
