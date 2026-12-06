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

__all__ = [
    "DEFAULT_LOGIN_DEST",
    "DEFAULT_MODEL",
    "LaunchSpec",
    "LaunchResult",
    "launch",
    "login_mounts",
    "opencode_argv",
    "utcnow",
]

DEFAULT_MODEL = "opencode-go/deepseek-v4.1-flash"
DEFAULT_LOGIN_DEST = "/home/arm/.local/share/opencode/auth.json"
EVENTS_PATH = "/sessions/events.jsonl"


def opencode_argv(prompt_file: str, model: str = DEFAULT_MODEL) -> list[str]:
    """Headless opencode on a prompt file; JSON events go to the session dir."""
    script = (
        f'opencode run --standalone --format json -m "$1" "$(cat "$2")" '
        f"> {EVENTS_PATH} 2> /sessions/opencode.stderr"
    )
    return ["sh", "-c", script, "opencode", model, prompt_file]


def login_mounts(
    home: Path, host_file: Path, dest: str = DEFAULT_LOGIN_DEST
) -> tuple[tuple[Path, str, str], ...]:
    """Mount one login file read-write; make its parent folder in the run home."""
    host_file = Path(host_file)
    if not host_file.is_file():
        raise FileNotFoundError(f"login file {host_file} is not a file")
    prefix = "/home/arm/"
    if not dest.startswith(prefix):
        raise ValueError(f"login destination must be below {prefix}: {dest!r}")
    parent = (Path(home) / dest[len(prefix):]).parent
    parent.mkdir(parents=True, exist_ok=True)
    return ((host_file, dest, "rw"),)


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
    extra_mounts: tuple[tuple[Path, str, str], ...] = ()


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
        extra_mounts=spec.extra_mounts,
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
                extra_mounts=spec.extra_mounts,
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
