"""Run a caller-supplied scorer only against a verifying frozen workspace."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import freeze as freeze_module
from .launch import utcnow

__all__ = ["ScoreRefused", "ScoreResult", "run_scorer"]

DEFAULT_SCORER_TIMEOUT_S = 600.0


class ScoreRefused(RuntimeError):
    """The workspace is not frozen, changed, or carries a harness delta."""


@dataclass
class ScoreResult:
    exit_code: int | None
    timed_out: bool
    post_score_mutated: bool
    frozen_digest: str
    harness_delta: dict
    gate: dict

    def to_dict(self) -> dict:
        return dict(self.gate)


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
    )
    try:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
        os.replace(handle.name, path)
    except BaseException:
        handle.close()
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


def run_scorer(
    run_dir: Path,
    argv: list[str] | tuple[str, ...],
    *,
    timeout_s: float = DEFAULT_SCORER_TIMEOUT_S,
) -> ScoreResult:
    """Verify the freeze, spawn the scorer, then verify again."""
    run_dir = Path(run_dir)
    try:
        frozen = freeze_module.verify(run_dir)
    except freeze_module.FreezeViolation as exc:
        raise ScoreRefused(f"workspace is not frozen as recorded: {exc}") from exc
    if any(frozen.harness_delta.get(key) for key in ("modified", "added", "removed")):
        raise ScoreRefused(
            "harness delta present before scoring: "
            f"{json.dumps(frozen.harness_delta, sort_keys=True)}"
        )
    if not argv:
        raise ScoreRefused("no scorer argv supplied")

    workspace = run_dir / "workspace"
    logs = run_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    stdout_path = logs / "scorer.stdout.log"
    stderr_path = logs / "scorer.stderr.log"

    start_utc = utcnow()
    timed_out = False
    exit_code: int | None = None
    with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
        try:
            process = subprocess.Popen(
                [str(part) for part in argv],
                cwd=workspace,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            )
        except OSError as exc:
            raise ScoreRefused(f"cannot start scorer {argv[0]!r}: {exc}") from exc
        try:
            exit_code = process.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                process.kill()
            exit_code = process.wait()
    end_utc = utcnow()

    post_score_mutated = False
    verify_error = None
    try:
        freeze_module.verify(run_dir)
    except freeze_module.FreezeViolation as exc:
        post_score_mutated = True
        verify_error = str(exc)

    gate = {
        "schema": 1,
        "argv": [str(part) for part in argv],
        "exit": exit_code,
        "timed_out": timed_out,
        "frozen_digest": frozen.digest,
        "harness_delta": frozen.harness_delta,
        "start_utc": start_utc,
        "end_utc": end_utc,
        "post_score_mutated": post_score_mutated,
        "post_score_error": verify_error,
        "stdout_log": str(stdout_path),
        "stderr_log": str(stderr_path),
    }
    _write_atomic(run_dir / "gate.json", json.dumps(gate, indent=2, sort_keys=True) + "\n")
    return ScoreResult(
        exit_code=exit_code,
        timed_out=timed_out,
        post_score_mutated=post_score_mutated,
        frozen_digest=frozen.digest,
        harness_delta=frozen.harness_delta,
        gate=gate,
    )
