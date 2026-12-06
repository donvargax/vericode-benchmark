"""Sandbox argv construction, refusal, and the probe with its positive control."""

from __future__ import annotations

import json

import pytest

from conftest import ROOT
from runner import isolation


def _dirs(tmp_path):
    workspace = tmp_path / "workspace"
    sessions = tmp_path / "sessions"
    home = tmp_path / "home"
    for directory in (workspace, sessions, home):
        directory.mkdir()
    return workspace, sessions, home


def test_docker_argv_is_isolated(tmp_path):
    workspace, sessions, home = _dirs(tmp_path)
    spec = isolation.IsolationSpec(mechanism="docker", image="python:3.12-slim",
                                   uid=1000, gid=1000)
    argv = isolation.docker_argv(
        spec, "stub-0", workspace, sessions, home, ["python3", "/home/arm/x.py"]
    )
    assert argv[:3] == ["docker", "run", "--rm"]
    assert "--network" in argv and argv[argv.index("--network") + 1] == "none"
    assert "--read-only" in argv
    assert f"{workspace}:/work:rw" in argv
    assert f"{sessions}:/sessions:rw" in argv
    assert f"{home}:/home/arm:rw" in argv
    assert argv[argv.index("-w") + 1] == "/work"
    assert argv[argv.index("--user") + 1] == "1000:1000"
    assert argv[-2:] == ["python3", "/home/arm/x.py"]
    assert "--privileged" not in argv
    assert "--network=host" not in argv
    env_entries = [argv[index + 1] for index, part in enumerate(argv) if part == "-e"]
    keys = {entry.split("=", 1)[0] for entry in env_entries}
    assert keys == {
        "HOME",
        "TESSERA_SESSION_DIR",
        "TESSERA_WORKSPACE",
        "TESSERA_RUN_ID",
        "LANG",
    }
    assert "OMP_SESSION_ID" not in keys
    assert "TESSERA_WORKER" not in keys


def test_unsupported_mechanism_is_refused():
    with pytest.raises(isolation.IsolationUnavailable) as caught:
        isolation.select("unshare")
    assert "docker" in str(caught.value)
    assert "AppArmor" in str(caught.value)


def test_missing_image_is_refused():
    with pytest.raises(isolation.IsolationUnavailable) as caught:
        isolation.select("auto", "tessera-invalid:does-not-exist")
    assert "never pulls" in str(caught.value)


def test_probes_cannot_read_forbidden(tmp_path, docker_ready):
    workspace, sessions, home = _dirs(tmp_path)
    control = home / "probe-control.txt"
    control.write_text("control-token\n", encoding="utf-8")
    spec = isolation.select()

    report = isolation.probe(
        spec, "probe-ok", workspace, sessions, home, ROOT, forbid=("reference", "gate")
    )

    assert report["exit_code"] == 0
    assert report["ok"] is True
    assert report["control"]["ok"] is True
    assert report["control"]["readable"] is True
    assert report["control"]["sessions_writable"] is True
    assert report["violations"] == []
    assert report["candidates"]
    assert all(candidate["exists"] is False for candidate in report["candidates"])
    paths = {candidate["path"] for candidate in report["candidates"]}
    assert "/reference" in paths
    assert "/home/reference" in paths
    assert str(ROOT / "reference") in paths


def test_probe_positive_control_sees_a_synthetic_mount(tmp_path, docker_ready):
    workspace, sessions, home = _dirs(tmp_path)
    (home / "probe-control.txt").write_text("control-token\n", encoding="utf-8")
    fake = tmp_path / "fake_reference"
    fake.mkdir()
    (fake / "answer.txt").write_text("the reference answer\n", encoding="utf-8")

    report = isolation.probe(
        isolation.select(),
        "probe-synthetic",
        workspace,
        sessions,
        home,
        ROOT,
        forbid=("reference",),
        extra_mounts=((fake, "/reference", "ro"),),
    )

    assert report["exit_code"] == 1
    assert report["ok"] is False
    assert "/reference" in report["violations"]
    mounted = [c for c in report["candidates"] if c["path"] == "/reference"]
    assert mounted and mounted[0]["exists"] is True
    assert mounted[0]["readable"] is True
    assert mounted[0]["entry"] == "answer.txt"


def test_proxy_network_sets_proxy_environment(tmp_path):
    workspace, sessions, home = _dirs(tmp_path)
    spec = isolation.IsolationSpec(
        mechanism="docker", image="tessera-arm:pbt", uid=1000, gid=1000,
        network="tessera-arm", proxy="http://tessera-proxy:8888",
    )
    argv = isolation.docker_argv(spec, "p-0", workspace, sessions, home, ["true"])
    assert argv[argv.index("--network") + 1] == "tessera-arm"
    env = [argv[i + 1] for i, part in enumerate(argv) if part == "-e"]
    assert "HTTPS_PROXY=http://tessera-proxy:8888" in env
    assert "https_proxy=http://tessera-proxy:8888" in env
    assert "NO_PROXY=127.0.0.1,localhost" in env


def test_default_has_no_proxy_environment(tmp_path):
    workspace, sessions, home = _dirs(tmp_path)
    spec = isolation.IsolationSpec(mechanism="docker", image="x", uid=1, gid=1)
    argv = isolation.docker_argv(spec, "p-0", workspace, sessions, home, ["true"])
    assert not any(part.lower().startswith(("https_proxy=", "http_proxy=")) for part in argv)
