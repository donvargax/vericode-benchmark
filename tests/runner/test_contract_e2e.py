"""Contract for the composed dry-run CLI and the artifacts it leaves on disk."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from conftest import RECORDED, ROOT, STUB_ARM
from runner import bundle

D7_STAGES = [
    "prepare",
    "probe-pre",
    "launch",
    "collect",
    "probe-post",
    "freeze",
    "preflight",
]
FORBIDDEN = {"reference", "gate", "mutants", "fixtures", "spec"}


def test_composed_dry_run(tmp_path):
    run_root = tmp_path / "root"
    before = sorted(ROOT.rglob("*"))

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "runner",
            "dry-run",
            "--run-root",
            str(run_root),
            "--arm",
            "stub",
            "--rep",
            "0",
            "--home-file",
            str(STUB_ARM),
            "--",
            "python3",
            "/home/arm/stub_arm.py",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        check=False,
    )
    assert completed.returncode == 0, completed.stderr

    run_dir = run_root / "stub-0"
    for name in (
        "run.json",
        "bundle.manifest.jsonl",
        "probes.json",
        "metrics.json",
        "manifest.jsonl",
        "freeze.json",
        "preflight.json",
    ):
        assert (run_dir / name).is_file(), name
    assert (run_dir / "logs" / "arm.stdout.log").is_file()
    assert (run_dir / "logs" / "arm.stderr.log").is_file()

    run_json = json.loads((run_dir / "run.json").read_text())
    assert run_json["status"] == "completed"
    assert [stage["name"] for stage in run_json["stages"]] == D7_STAGES

    metrics = json.loads((run_dir / "metrics.json").read_text())
    assert metrics["reconciled"] is True
    assert metrics["complete"] is True
    assert metrics["clock_ok"] is True

    probes = json.loads((run_dir / "probes.json").read_text())
    assert probes["pre"]["ok"] is True
    assert probes["post"]["ok"] is True

    recorded = bundle.recorded_digest(RECORDED)
    freeze_json = json.loads((run_dir / "freeze.json").read_text())
    assert (
        freeze_json["bundle_digest"]
        == run_json["bundle"]["workspace_digest"]
        == recorded
    )
    manifest_rows = [
        json.loads(line)
        for line in (run_dir / "manifest.jsonl").read_text().splitlines()
    ]
    assert any(row["path"] == "arm_added.txt" for row in manifest_rows)

    preflight = json.loads((run_dir / "preflight.json").read_text())
    assert preflight["refused"] is True
    assert preflight["control"]["ok"] is True

    workspace_paths = [
        path.relative_to(run_dir / "workspace")
        for path in (run_dir / "workspace").rglob("*")
    ]
    assert all(not (set(path.parts) & FORBIDDEN) for path in workspace_paths)

    assert sorted(ROOT.rglob("*")) == before
    assert not (ROOT / "runs").exists()
