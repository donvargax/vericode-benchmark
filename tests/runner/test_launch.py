"""Arm launch: clean environment, wall clock, logs, and timeout removal."""

from __future__ import annotations

import json
import subprocess

from conftest import STUB_ARM
from runner import isolation
from runner import run as run_module


def _make_run(tmp_path, rep):
    return run_module.new_run(
        tmp_path / "root", "stub", rep, home_files=[(STUB_ARM, "stub_arm.py")]
    )


def test_isolated_launch_records_wall_clock(tmp_path, docker_ready, monkeypatch):
    monkeypatch.setenv("TESSERA_SENTINEL_HOST_ONLY", "leaked")
    monkeypatch.setenv("TESSERA_WORKER", "leaked-worker")
    paths = _make_run(tmp_path, 1)
    spec = isolation.select()

    result = run_module.launch_run(
        paths, spec, ["python3", "/home/arm/stub_arm.py"], wall_cap_s=60
    )

    assert result["exit"] == 0
    assert result["timed_out"] is False
    assert result["wall_clock_s"] > 0
    assert result["start_utc"] and result["end_utc"]
    assert "--network" in result["command"]
    assert result["command"][result["command"].index("--network") + 1] == "none"
    assert paths.logs.joinpath("arm.stdout.log").is_file()
    assert paths.logs.joinpath("arm.stderr.log").is_file()

    snapshot = json.loads((paths.sessions / "env.json").read_text())
    environment = snapshot["env"]
    assert snapshot["cwd"] == "/work"
    assert environment["HOME"] == "/home/arm"
    assert environment["TESSERA_WORKSPACE"] == "/work"
    assert environment["TESSERA_RUN_ID"] == "stub-1"
    assert "TESSERA_SENTINEL_HOST_ONLY" not in environment
    assert "TESSERA_WORKER" not in environment
    assert "OMP_SESSION_ID" not in environment
    assert (paths.workspace / "arm_added.txt").read_text() == "arm artifact\n"


def test_timeout_records_wall_clock(tmp_path, docker_ready):
    paths = _make_run(tmp_path, 2)
    spec = isolation.select()

    result = run_module.launch_run(
        paths,
        spec,
        ["python3", "/home/arm/stub_arm.py", "--sleep", "30"],
        wall_cap_s=2,
    )

    assert result["timed_out"] is True
    assert result["wall_clock_s"] >= 2
    assert result["start_utc"] and result["end_utc"]
    listing = subprocess.run(
        ["docker", "ps", "-a", "--filter", f"name=tessera-{paths.run_id}",
         "--format", "{{.Names}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert listing.stdout.strip() == ""
