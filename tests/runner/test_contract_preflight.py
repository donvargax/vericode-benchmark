"""Contract for the preflight CLI: a formal tree is refused without a worker."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from conftest import CI_SCRIPT, ROOT
from runner import run as run_module


def _preflight(run_root, work_dir):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "runner",
            "preflight",
            "--run-root",
            str(run_root),
            "--arm",
            "stub",
            "--rep",
            "0",
            "--ci-script",
            str(CI_SCRIPT),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "TMPDIR": str(work_dir),
        },
        check=False,
    )


def test_formal_tree_refused_without_worker_and_control(tmp_path):
    paths = run_module.new_run(tmp_path / "root", "stub", 0)
    work_dir = tmp_path / "preflight-work"
    work_dir.mkdir()

    completed = _preflight(tmp_path / "root", work_dir)
    assert completed.returncode == 0, completed.stderr

    payload = json.loads(paths.preflight_json.read_text())
    assert payload["refused"] is True
    assert payload["exit_code"] not in (0, None)
    assert payload["missing"] == [
        "TESSERA_WORKER",
        "TESSERA_WORKER_ZONE",
        "TESSERA_GCLOUD_REMOTE",
    ]
    assert "ci: refused:" in payload["stderr"]
    assert payload["suite_skipped"] is True

    control = payload["control"]
    assert control["ok"] is True
    assert control["exit_code"] == 0
    assert "ci: no formal directories found" in control["stdout"]

    assert list(work_dir.iterdir()) == []
