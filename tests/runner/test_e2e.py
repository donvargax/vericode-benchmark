"""The composed dry run and CLI behavior."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from conftest import BUNDLE, CI_SCRIPT, RECORDED, ROOT, STUB_ARM
from runner import bundle
from runner import cli
from runner import isolation
from runner import run as run_module


def _dry_run(tmp_path):
    return run_module.dry_run(
        tmp_path / "root",
        "stub",
        0,
        source=BUNDLE,
        recorded=RECORDED,
        home_files=[(STUB_ARM, "stub_arm.py")],
        ci_script=CI_SCRIPT,
    )


def test_help_works_without_docker():
    completed = subprocess.run(
        [sys.executable, "-m", "runner", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        check=False,
    )
    assert completed.returncode == 0
    assert "dry-run" in completed.stdout
    assert "prepare" in completed.stdout


def test_new_run_refuses_an_existing_run(tmp_path):
    run_module.new_run(tmp_path / "root", "stub", 0)
    with pytest.raises(run_module.RunError):
        run_module.new_run(tmp_path / "root", "stub", 0)


def test_new_run_validates_names(tmp_path):
    with pytest.raises(run_module.RunError):
        run_module.new_run(tmp_path / "root", "Stub Arm", 0)
    with pytest.raises(run_module.RunError):
        run_module.new_run(tmp_path / "root", "stub", -1)


def test_dry_run(tmp_path, docker_ready):
    state = _dry_run(tmp_path)
    run_dir = tmp_path / "root" / "stub-0"

    assert state["status"] == "completed"
    assert [stage["name"] for stage in state["stages"]] == [
        "prepare",
        "probe-pre",
        "launch",
        "collect",
        "probe-post",
        "freeze",
        "preflight",
    ]

    recorded = bundle.recorded_digest(RECORDED)
    run_json = json.loads((run_dir / "run.json").read_text())
    assert run_json["bundle"]["workspace_digest"] == recorded
    assert run_json["bundle"]["recorded"] == recorded
    assert run_json["launch"]["exit"] == 0
    assert run_json["launch"]["timed_out"] is False
    assert run_json["launch"]["wall_clock_s"] > 0

    manifest_rows = [
        json.loads(line)
        for line in (run_dir / "bundle.manifest.jsonl").read_text().splitlines()
    ]
    assert len(manifest_rows) == run_json["bundle"]["files"]
    workspace_files = {
        path.relative_to(run_dir / "workspace").as_posix()
        for path in (run_dir / "workspace").rglob("*")
        if path.is_file()
    }
    assert {row["path"] for row in manifest_rows} == {
        bundle.relative(BUNDLE, path) for path in bundle.source_files(BUNDLE)
    }
    assert "arm_added.txt" in workspace_files

    probes = json.loads((run_dir / "probes.json").read_text())
    assert probes["pre"]["ok"] is True
    assert probes["post"]["ok"] is True
    assert probes["pre"]["control"]["ok"] is True
    assert probes["post"]["control"]["ok"] is True

    metrics = json.loads((run_dir / "metrics.json").read_text())
    assert metrics["reconciled"] is True
    assert metrics["complete"] is True
    assert metrics["clock_ok"] is True
    assert metrics["request_tokens"] == 175
    assert metrics["component_tokens"] == 175
    assert metrics["context_tokens"] == 175
    assert metrics["auxiliary"]["tokens"] == 15
    assert metrics["requests"] == 1
    assert metrics["tools"] == 1
    assert metrics["turns"] == 1
    assert metrics["wall_clock_s"] > 0

    freeze_rows = [
        json.loads(line) for line in (run_dir / "manifest.jsonl").read_text().splitlines()
    ]
    kinds = {row["kind"] for row in freeze_rows}
    assert {"dir", "file"} <= kinds
    assert any(row["path"] == "arm_added.txt" for row in freeze_rows)
    freeze_json = json.loads((run_dir / "freeze.json").read_text())
    assert freeze_json["bundle_digest"] == recorded
    assert freeze_json["digest"]
    assert freeze_json["harness_delta"] == {"modified": [], "added": [], "removed": []}

    preflight = json.loads((run_dir / "preflight.json").read_text())
    assert preflight["refused"] is True
    assert preflight["control"]["ok"] is True
    assert preflight["missing"] == [
        "TESSERA_WORKER",
        "TESSERA_WORKER_ZONE",
        "TESSERA_GCLOUD_REMOTE",
    ]

    forbidden = {"reference", "gate", "mutants", "fixtures", "spec"}
    workspace_paths = [
        path.relative_to(run_dir / "workspace") for path in (run_dir / "workspace").rglob("*")
    ]
    assert all(not (set(path.parts) & forbidden) for path in workspace_paths)

    assert (run_dir / "logs" / "arm.stdout.log").is_file()
    assert (run_dir / "logs" / "arm.stderr.log").is_file()
    assert not (ROOT / "runs").exists()


def test_probe_canary_failure_exits_4(tmp_path, monkeypatch):
    monkeypatch.setattr(
        isolation,
        "select",
        lambda mechanism="auto", image=isolation.DEFAULT_IMAGE: isolation.IsolationSpec(),
    )

    def failing_probe(*args, **kwargs):
        return {"ok": False, "violations": ["/reference"], "control": {"ok": True}}

    monkeypatch.setattr(isolation, "probe", failing_probe)

    code = cli.main(
        [
            "dry-run",
            "--run-root",
            str(tmp_path / "root"),
            "--arm",
            "stub",
            "--rep",
            "0",
            "--home-file",
            str(STUB_ARM),
            "--",
            "python3",
            "/home/arm/stub_arm.py",
        ]
    )
    assert code == 4
    run_json = json.loads((tmp_path / "root" / "stub-0" / "run.json").read_text())
    assert run_json["status"] == "failed"
    probes = json.loads((tmp_path / "root" / "stub-0" / "probes.json").read_text())
    assert probes["pre"]["ok"] is False


def test_missing_image_exits_2(tmp_path):
    code = cli.main(
        [
            "dry-run",
            "--run-root",
            str(tmp_path / "root"),
            "--arm",
            "stub",
            "--rep",
            "0",
            "--image",
            "tessera-invalid:does-not-exist",
            "--",
            "python3",
            "/home/arm/stub_arm.py",
        ]
    )
    assert code == 2
