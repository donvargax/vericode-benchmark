"""Prove the remote-only rule by delegating to ``scripts/ci.sh``.

The script is copied into a throwaway tree that contains only the script and a
formal directory marker; the three dispatch variables are removed from the
child environment.  The script must refuse.  A second tree without a formal
directory is the affirmative control: the same invocation must succeed and
report that no formal directory exists.  Neither tree is the repository root,
and the repository suite is never run.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["Refusal", "formal_refusal", "no_formal_control"]

DISPATCH_VARIABLES = (
    "TESSERA_WORKER",
    "TESSERA_WORKER_ZONE",
    "TESSERA_GCLOUD_REMOTE",
)
REFUSAL_MARKER = "ci: refused:"
NO_FORMAL_MARKER = "ci: no formal directories found"
NO_TESTS_MARKER = "ci: no Python tests found"
TIMEOUT_S = 60.0
_OUTPUT_LIMIT = 8000


@dataclass
class Refusal:
    refused: bool
    missing: list[str]
    exit_code: int | None
    command: list[str]
    stdout: str
    stderr: str
    suite_skipped: bool
    timed_out: bool = False
    control: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "refused": self.refused,
            "missing": list(self.missing),
            "exit_code": self.exit_code,
            "command": list(self.command),
            "stdout": self.stdout,
            "stderr": self.stderr,
            "suite_skipped": self.suite_skipped,
            "timed_out": self.timed_out,
            "control": dict(self.control),
        }


def _scrubbed_environment() -> dict:
    env = os.environ.copy()
    for name in DISPATCH_VARIABLES:
        env.pop(name, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _make_tree(ci_script: Path, work_dir: Path | None) -> Path:
    tree = Path(tempfile.mkdtemp(prefix="tessera-preflight-", dir=work_dir))
    destination = tree / "scripts" / "ci.sh"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(Path(ci_script).read_bytes())
    destination.chmod(0o755)
    return tree


def _run(tree: Path) -> tuple[list[str], int | None, str, str, bool]:
    command = ["bash", "scripts/ci.sh"]
    try:
        completed = subprocess.run(
            command,
            cwd=tree,
            env=_scrubbed_environment(),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (
            exc.stdout or ""
        )
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (
            exc.stderr or ""
        )
        return command, None, stdout[-_OUTPUT_LIMIT:], stderr[-_OUTPUT_LIMIT:], True
    return (
        command,
        completed.returncode,
        completed.stdout[-_OUTPUT_LIMIT:],
        completed.stderr[-_OUTPUT_LIMIT:],
        False,
    )


def formal_refusal(ci_script: Path, work_dir: Path | None = None) -> Refusal:
    """Copy ``ci.sh`` beside a formal marker, run it, and require refusal."""
    tree = _make_tree(ci_script, work_dir)
    try:
        formal = tree / "bundle" / "lean" / "README.md"
        formal.parent.mkdir(parents=True, exist_ok=True)
        formal.write_text("formal directory marker\n", encoding="utf-8")
        command, exit_code, stdout, stderr, timed_out = _run(tree)
    finally:
        shutil.rmtree(tree, ignore_errors=True)

    missing = [name for name in DISPATCH_VARIABLES if name in stderr]
    refused = (
        not timed_out
        and exit_code is not None
        and exit_code != 0
        and REFUSAL_MARKER in stderr
        and len(missing) == len(DISPATCH_VARIABLES)
    )
    return Refusal(
        refused=refused,
        missing=missing,
        exit_code=exit_code,
        command=command,
        stdout=stdout,
        stderr=stderr,
        suite_skipped=NO_TESTS_MARKER in stdout,
        timed_out=timed_out,
    )


def no_formal_control(ci_script: Path, work_dir: Path | None = None) -> dict:
    """Run ``ci.sh`` in a tree with no formal directory; it must succeed."""
    tree = _make_tree(ci_script, work_dir)
    try:
        command, exit_code, stdout, stderr, timed_out = _run(tree)
    finally:
        shutil.rmtree(tree, ignore_errors=True)
    ok = (
        not timed_out
        and exit_code == 0
        and NO_FORMAL_MARKER in stdout
    )
    return {
        "ok": ok,
        "exit_code": exit_code,
        "command": command,
        "stdout": stdout,
        "stderr": stderr,
        "timed_out": timed_out,
    }
