"""Freeze manifest, verification, harness delta, and score refusal."""

from __future__ import annotations

import json
import sys

import pytest

from conftest import BUNDLE, RECORDED, STUB_SCORER
from runner import cli
from runner import freeze as freeze_module
from runner import run as run_module
from runner.score import ScoreRefused, run_scorer


def _prepared_run(tmp_path, rep=0):
    paths = run_module.new_run(tmp_path / "root", "stub", rep)
    run_module.prepare_run(paths, BUNDLE, RECORDED)
    return paths


def _scorer():
    return [sys.executable, str(STUB_SCORER)]


def test_freeze_includes_arm_files_and_bytecode(tmp_path):
    paths = _prepared_run(tmp_path)
    (paths.workspace / "arm_added.txt").write_text("arm artifact\n")
    cache = paths.workspace / "__pycache__"
    cache.mkdir()
    (cache / "impl.cpython-312.pyc").write_bytes(b"bytecode")

    frozen = run_module.freeze_run(paths)
    rows = [json.loads(line) for line in paths.manifest_jsonl.read_text().splitlines()]
    by_path = {row["path"]: row for row in rows}

    assert by_path["arm_added.txt"]["kind"] == "file"
    assert by_path["arm_added.txt"]["size"] == len(b"arm artifact\n")
    assert by_path["__pycache__"]["kind"] == "dir"
    assert by_path["__pycache__/impl.cpython-312.pyc"]["kind"] == "file"
    assert by_path["impl.py"]["sha256"]
    assert frozen.files > 0 and frozen.dirs > 0
    assert frozen.bundle_digest == json.loads(paths.run_json.read_text())["bundle"][
        "workspace_digest"
    ]
    assert freeze_module.verify(paths.run_dir).digest == frozen.digest
    assert frozen.harness_delta == {"modified": [], "added": [], "removed": []}


def test_verify_detects_added_modified_and_removed(tmp_path):
    paths = _prepared_run(tmp_path)
    run_module.freeze_run(paths)

    added = paths.workspace / "extra.txt"
    added.write_text("extra\n")
    with pytest.raises(freeze_module.FreezeViolation):
        freeze_module.verify(paths.run_dir)
    added.unlink()

    target = paths.workspace / "impl.py"
    original = target.read_bytes()
    target.write_bytes(original + b"\n# changed\n")
    with pytest.raises(freeze_module.FreezeViolation):
        freeze_module.verify(paths.run_dir)
    target.write_bytes(original)

    removed = paths.workspace / "TASK.md"
    backup = removed.read_bytes()
    removed.unlink()
    with pytest.raises(freeze_module.FreezeViolation):
        freeze_module.verify(paths.run_dir)
    removed.write_bytes(backup)

    assert freeze_module.verify(paths.run_dir)


def test_escaping_symlink_refuses_the_freeze(tmp_path):
    paths = _prepared_run(tmp_path)
    (paths.workspace / "escape").symlink_to("../../reference")
    with pytest.raises(freeze_module.FreezeViolation) as caught:
        run_module.freeze_run(paths)
    assert "escape" in str(caught.value)


def test_internal_symlink_is_recorded_by_target(tmp_path):
    paths = _prepared_run(tmp_path)
    (paths.workspace / "alias.py").symlink_to("impl.py")
    run_module.freeze_run(paths)
    rows = [json.loads(line) for line in paths.manifest_jsonl.read_text().splitlines()]
    alias = [row for row in rows if row["path"] == "alias.py"][0]
    assert alias["kind"] == "symlink"
    assert alias["target"] == "impl.py"
    assert alias["sha256"]


def test_harness_delta_reports_modification_and_addition(tmp_path):
    paths = _prepared_run(tmp_path)
    runtime = paths.workspace / "harness" / "runtime.py"
    runtime.write_bytes(runtime.read_bytes() + b"\n# arm edit\n")
    (paths.workspace / "harness" / "extra.py").write_text("extra\n")

    frozen = run_module.freeze_run(paths)
    assert frozen.harness_delta["modified"] == ["harness/runtime.py"]
    assert frozen.harness_delta["added"] == ["harness/extra.py"]
    assert frozen.harness_delta["removed"] == []


def test_score_refused_before_freeze(tmp_path):
    paths = _prepared_run(tmp_path)
    marker = paths.run_dir / "scorer-marker.txt"
    with pytest.raises(ScoreRefused):
        run_scorer(
            paths.run_dir,
            _scorer() + ["--marker", str(marker)],
        )
    assert not marker.exists()
    assert not paths.gate_json.exists()


def test_corrupt_manifest_is_score_refused(tmp_path):
    paths = _prepared_run(tmp_path)
    run_module.freeze_run(paths)
    paths.manifest_jsonl.write_text("not json\n")
    marker = paths.run_dir / "scorer-marker.txt"

    with pytest.raises(ScoreRefused) as caught:
        run_scorer(paths.run_dir, _scorer() + ["--marker", str(marker)])
    message = str(caught.value)
    assert "freeze manifest" in message
    assert "not valid JSON" in message
    assert not marker.exists()
    with pytest.raises(freeze_module.FreezeViolation):
        freeze_module.verify(paths.run_dir)


def test_corrupt_freeze_record_is_score_refused(tmp_path):
    paths = _prepared_run(tmp_path)
    run_module.freeze_run(paths)
    paths.freeze_json.write_text("{not json")
    marker = paths.run_dir / "scorer-marker.txt"

    with pytest.raises(ScoreRefused) as caught:
        run_scorer(paths.run_dir, _scorer() + ["--marker", str(marker)])
    message = str(caught.value)
    assert "freeze record" in message
    assert "not valid JSON" in message
    assert not marker.exists()


def test_manifest_row_missing_path_is_score_refused(tmp_path):
    paths = _prepared_run(tmp_path)
    run_module.freeze_run(paths)
    row = {"kind": "file", "sha256": "0" * 64, "size": 1, "target": None}
    paths.manifest_jsonl.write_text(json.dumps(row) + "\n")
    marker = paths.run_dir / "scorer-marker.txt"

    with pytest.raises(ScoreRefused) as caught:
        run_scorer(paths.run_dir, _scorer() + ["--marker", str(marker)])
    message = str(caught.value)
    assert "missing a required field" in message
    assert "'path'" in message
    assert not marker.exists()


def test_cli_score_exits_3_on_corrupt_freeze(tmp_path, capsys):
    paths = _prepared_run(tmp_path)
    run_module.freeze_run(paths)
    paths.freeze_json.write_text("{not json")
    marker = paths.run_dir / "scorer-marker.txt"

    code = cli.main(
        [
            "score",
            "--run-root",
            str(tmp_path / "root"),
            "--arm",
            "stub",
            "--rep",
            "0",
            "--",
            sys.executable,
            str(STUB_SCORER),
            "--marker",
            str(marker),
        ]
    )
    captured = capsys.readouterr()
    assert code == 3
    assert "runner: evidence failure" in captured.err
    assert not marker.exists()


def test_score_refused_on_harness_delta(tmp_path):
    paths = _prepared_run(tmp_path)
    runtime = paths.workspace / "harness" / "runtime.py"
    runtime.write_bytes(runtime.read_bytes() + b"\n# arm edit\n")
    run_module.freeze_run(paths)
    marker = paths.run_dir / "scorer-marker.txt"
    with pytest.raises(ScoreRefused):
        run_scorer(paths.run_dir, _scorer() + ["--marker", str(marker)])
    assert not marker.exists()


def test_score_runs_after_freeze(tmp_path):
    paths = _prepared_run(tmp_path)
    run_module.freeze_run(paths)
    marker = paths.run_dir / "scorer-marker.txt"

    result = run_scorer(
        paths.run_dir, _scorer() + ["--marker", str(marker)]
    )

    assert result.exit_code == 0
    assert result.post_score_mutated is False
    assert marker.read_text() == "scorer ran\n"
    gate = json.loads(paths.gate_json.read_text())
    assert gate["exit"] == 0
    assert gate["frozen_digest"] == result.frozen_digest
    assert gate["post_score_mutated"] is False


def test_score_detects_post_score_mutation(tmp_path):
    paths = _prepared_run(tmp_path)
    run_module.freeze_run(paths)
    marker = paths.run_dir / "scorer-marker.txt"

    result = run_scorer(
        paths.run_dir, _scorer() + ["--marker", str(marker), "--mutate"]
    )

    assert result.exit_code == 0
    assert result.post_score_mutated is True
    gate = json.loads(paths.gate_json.read_text())
    assert gate["post_score_mutated"] is True
    assert "freeze manifest mismatch" in gate["post_score_error"]
