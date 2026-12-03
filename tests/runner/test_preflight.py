"""Remote-only refusal by delegation, its control, and the compiler scan."""

from __future__ import annotations

import os
import re
import stat

from conftest import CI_SCRIPT, STUB_ARM
from runner import isolation
from runner.preflight import (
    DISPATCH_VARIABLES,
    formal_refusal,
    no_formal_control,
)
from runner import run as run_module


def test_formal_tree_refused_without_worker(tmp_path):
    refusal = formal_refusal(CI_SCRIPT, work_dir=tmp_path)

    assert refusal.refused is True
    assert refusal.exit_code not in (0, None)
    assert refusal.missing == list(DISPATCH_VARIABLES)
    assert "ci: refused:" in refusal.stderr
    assert refusal.suite_skipped is True
    assert "ci: no formal directories found" not in refusal.stdout
    assert list(tmp_path.iterdir()) == []


def test_no_formal_control(tmp_path):
    control = no_formal_control(CI_SCRIPT, work_dir=tmp_path)
    assert control["ok"] is True
    assert control["exit_code"] == 0
    assert "ci: no formal directories found" in control["stdout"]
    assert list(tmp_path.iterdir()) == []


def _make_executable(path):
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _write_shim(path, log, real):
    script = f"""#!/bin/sh
printf '%s\\n' "$*" >> {str(log)!r}
exec {real} "$@"
"""
    path.write_text(script)
    _make_executable(path)


def _write_forbidden_shim(path, name, log):
    """Record an invocation and fail loudly; a compiler must never be called."""
    script = f"""#!/bin/sh
printf '%s\\n' "{name} $*" >> {str(log)!r}
exit 97
"""
    path.write_text(script)
    _make_executable(path)


def test_runner_never_invokes_a_compiler(tmp_path, docker_ready, monkeypatch):
    log = tmp_path / "argv.log"
    log.write_text("")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    real_bash = "/bin/bash"
    from shutil import which

    real_docker = os.path.realpath(which("docker"))
    _write_shim(bin_dir / "bash", log, real_bash)
    _write_shim(bin_dir / "docker", log, real_docker)

    compiler_log = tmp_path / "compiler.log"
    compiler_log.write_text("")
    for name in ("lake", "tlc", "nix"):
        _write_forbidden_shim(bin_dir / name, name, compiler_log)

    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ.get('PATH', '')}")
    monkeypatch.setenv("TESSERA_WORKER", "not-used")
    monkeypatch.setenv("TESSERA_WORKER_ZONE", "not-used")
    monkeypatch.setenv("TESSERA_GCLOUD_REMOTE", "not-used")

    formal_refusal(CI_SCRIPT, work_dir=tmp_path)

    paths = run_module.new_run(
        tmp_path / "root", "stub", 0, home_files=[(STUB_ARM, "stub_arm.py")]
    )
    run_module.launch_run(
        paths, isolation.select(), ["python3", "/home/arm/stub_arm.py"], wall_cap_s=60
    )

    lines = [line for line in log.read_text().splitlines() if line.strip()]
    assert any(line.startswith("run ") and "--network none" in line for line in lines)
    assert any("scripts/ci.sh" in line for line in lines)
    forbidden = re.compile(r"\b(lake|tlc)\b|nix build|nix develop")
    offending = [line for line in lines if forbidden.search(line)]
    assert offending == []
    assert compiler_log.read_text() == ""
