"""Contracts for the isolated arm launch and its timeout clock record."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from conftest import ROOT, STUB_ARM
from runner import isolation
from runner import run as run_module

CONTRACT_PROBE = Path(__file__).resolve().parent / "contract_arm_probe.py"


def _make_run(tmp_path, rep, home_files):
    return run_module.new_run(tmp_path / "root", "stub", rep, home_files=home_files)


def test_arm_launch_is_isolated(tmp_path, docker_ready, monkeypatch):
    monkeypatch.setenv("TESSERA_HOST_ONLY_SENTINEL", "host-only-sentinel")
    monkeypatch.setenv("TESSERA_WORKER", "host-worker")
    paths = _make_run(
        tmp_path, 1, [(CONTRACT_PROBE, "contract_arm_probe.py")]
    )
    spec = isolation.select()

    run_module.launch_run(
        paths,
        spec,
        ["python3", "/home/arm/contract_arm_probe.py", str(ROOT)],
        wall_cap_s=60,
    )

    observation = json.loads((paths.sessions / "observation.json").read_text())
    assert observation["host_root_exists"] is False
    assert observation["cwd"] == "/work"
    environment = observation["env"]
    assert environment["HOME"] == "/home/arm"
    assert "TESSERA_HOST_ONLY_SENTINEL" not in environment
    assert "TESSERA_WORKER" not in environment
    assert "OMP_SESSION_ID" not in environment
    assert observation["writes"] == {"work": True, "sessions": True, "home": True}

    run_json = json.loads(paths.run_json.read_text())
    assert run_json["launch"]["exit"] == 0
    assert paths.logs.joinpath("arm.stdout.log").is_file()
    assert paths.logs.joinpath("arm.stderr.log").is_file()

    isolation_info = run_json["isolation"]
    assert isolation_info["mechanism"] == "docker"
    command = isolation_info["command"]
    assert command[0] == "docker"
    assert command[command.index("--network") + 1] == "none"
    assert command.count("--read-only") == 1
    assert command.count("--tmpfs") == 1
    assert command[command.index("--tmpfs") + 1] == "/tmp:rw,size=256m"
    mounts = [command[index + 1] for index, part in enumerate(command) if part == "-v"]
    assert len(mounts) == 3
    assert all(mount.endswith(":rw") for mount in mounts)
    assert not any(str(ROOT) in mount for mount in mounts)
    assert mounts == [
        f"{paths.workspace}:/work:rw",
        f"{paths.sessions}:/sessions:rw",
        f"{paths.home}:/home/arm:rw",
    ]
    environment_entries = [
        command[index + 1] for index, part in enumerate(command) if part == "-e"
    ]
    parsed_environment = dict(entry.split("=", 1) for entry in environment_entries)
    assert set(parsed_environment) == {
        "HOME",
        "TESSERA_SESSION_DIR",
        "TESSERA_WORKSPACE",
        "TESSERA_RUN_ID",
        "LANG",
    }
    assert parsed_environment == {
        "HOME": "/home/arm",
        "TESSERA_SESSION_DIR": "/sessions",
        "TESSERA_WORKSPACE": "/work",
        "TESSERA_RUN_ID": paths.run_id,
        "LANG": "C.UTF-8",
    }
    assert command[command.index("-w") + 1] == "/work"


def test_timeout_records_clock_and_removes_container(tmp_path, docker_ready):
    paths = _make_run(tmp_path, 2, [(STUB_ARM, "stub_arm.py")])
    spec = isolation.select()

    run_module.launch_run(
        paths,
        spec,
        ["python3", "/home/arm/stub_arm.py", "--sleep", "30"],
        wall_cap_s=2,
    )

    run_json = json.loads(paths.run_json.read_text())
    assert run_json["launch"]["timed_out"] is True
    assert run_json["launch"]["wall_clock_s"] >= 2.0
    assert run_json["launch"]["start_utc"]
    assert run_json["launch"]["end_utc"]

    listing = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            f"name=tessera-{paths.run_id}",
            "--format",
            "{{.Names}}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert listing.stdout.strip() == ""
