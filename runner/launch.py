"""Launch the arm inside the sandbox and record its wall clock.

Monotonic and UTC readings are captured around the ``docker run`` process and
recorded in a ``finally`` path, so a nonzero exit, a signal death, and a
timeout all carry the same four values.  The arm environment is the
container's; no host environment variable is forwarded.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import isolation

__all__ = ["LaunchSpec", "LaunchResult", "launch", "utcnow"]


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class LaunchSpec:
    run_id: str
    workspace: Path
    sessions: Path
    home: Path
    logs_dir: Path
    argv: list[str]
    spec: isolation.IsolationSpec
    timeout_s: float = 900.0


@dataclass
class LaunchResult:
    exit_code: int | None
    timed_out: bool
    wall_clock_s: float
    start_utc: str
    end_utc: str
    command: list[str]
    container_name: str
    stdout_log: str
    stderr_log: str

    def to_dict(self) -> dict:
        return {
            "exit": self.exit_code,
            "timed_out": self.timed_out,
            "wall_clock_s": self.wall_clock_s,
            "start_utc": self.start_utc,
            "end_utc": self.end_utc,
            "command": list(self.command),
            "container": self.container_name,
            "stdout_log": self.stdout_log,
            "stderr_log": self.stderr_log,
        }


def launch(spec: LaunchSpec) -> LaunchResult:
    """Run the arm container, recording the clock even on failure."""
    logs_dir = Path(spec.logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    stdout_path = logs_dir / "arm.stdout.log"
    stderr_path = logs_dir / "arm.stderr.log"
    command = isolation.docker_argv(
        spec.spec,
        spec.run_id,
        spec.workspace,
        spec.sessions,
        spec.home,
        spec.argv,
    )
    start_utc = ""
    end_utc = ""
    started = 0.0
    exit_code: int | None = None
    timed_out = False
    try:
        start_utc = utcnow()
        started = time.monotonic()
        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
            exit_code, timed_out = isolation.run(
                spec.spec,
                spec.run_id,
                spec.workspace,
                spec.sessions,
                spec.home,
                spec.argv,
                timeout_s=spec.timeout_s,
                stdout=stdout,
                stderr=stderr,
            )
    finally:
        end_utc = utcnow()
        wall_clock_s = max(0.0, time.monotonic() - started) if started else 0.0
    return LaunchResult(
        exit_code=exit_code,
        timed_out=timed_out,
        wall_clock_s=wall_clock_s,
        start_utc=start_utc,
        end_utc=end_utc,
        command=command,
        container_name=f"tessera-{spec.run_id}",
        stdout_log=str(stdout_path),
        stderr_log=str(stderr_path),
    )
