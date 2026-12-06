"""Run layout and stage orchestration.

A run lives at ``run_root/<arm>-<rep>/`` and owns its workspace, session
directory, home, logs, and JSON observables.  The arm's own exit status is
recorded rather than converted into a runner failure; the runner fails only
when preparation, isolation, probing, freezing, or preflight cannot proceed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from . import bundle as bundle_module
from . import freeze as freeze_module
from . import isolation
from .preflight import formal_refusal, no_formal_control
from . import session as session_module
from .launch import LaunchSpec, launch, utcnow

__all__ = [
    "RunPaths",
    "RunError",
    "ProbeFailure",
    "PreflightExpectationError",
    "run_paths",
    "new_run",
    "prepare_run",
    "probe_run",
    "launch_run",
    "collect_run",
    "freeze_run",
    "preflight_run",
    "dry_run",
]

SCHEMA = 1
DEFAULT_FORBIDDEN = ("reference", "gate", "mutants", "fixtures", "spec")
CLOCK_SLACK_S = 5.0
_ARM_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class RunError(RuntimeError):
    """A run cannot be created or a stage cannot proceed."""


class ProbeFailure(RuntimeError):
    """The isolation probe reported a leak or an untrustworthy control."""


class PreflightExpectationError(RuntimeError):
    """The remote-only rule did not hold in the throwaway tree."""


@dataclass(frozen=True)
class RunPaths:
    root: Path
    arm: str
    rep: int

    @property
    def run_id(self) -> str:
        return f"{self.arm}-{self.rep}"

    @property
    def run_dir(self) -> Path:
        return Path(self.root) / self.run_id

    @property
    def workspace(self) -> Path:
        return self.run_dir / "workspace"

    @property
    def sessions(self) -> Path:
        return self.run_dir / "sessions"

    @property
    def home(self) -> Path:
        return self.run_dir / "home"

    @property
    def logs(self) -> Path:
        return self.run_dir / "logs"

    @property
    def run_json(self) -> Path:
        return self.run_dir / "run.json"

    @property
    def bundle_manifest(self) -> Path:
        return self.run_dir / "bundle.manifest.jsonl"

    @property
    def probes_json(self) -> Path:
        return self.run_dir / "probes.json"

    @property
    def metrics_json(self) -> Path:
        return self.run_dir / "metrics.json"

    @property
    def manifest_jsonl(self) -> Path:
        return self.run_dir / "manifest.jsonl"

    @property
    def freeze_json(self) -> Path:
        return self.run_dir / "freeze.json"

    @property
    def preflight_json(self) -> Path:
        return self.run_dir / "preflight.json"

    @property
    def gate_json(self) -> Path:
        return self.run_dir / "gate.json"


def _validate(arm: str, rep: int) -> None:
    if not isinstance(arm, str) or not _ARM_RE.match(arm):
        raise RunError(
            f"arm must match [a-z0-9][a-z0-9-]*, got {arm!r}"
        )
    if not isinstance(rep, int) or isinstance(rep, bool) or rep < 0:
        raise RunError(f"rep must be a non-negative integer, got {rep!r}")


def run_paths(root: Path, arm: str, rep: int) -> RunPaths:
    _validate(arm, rep)
    return RunPaths(root=Path(root).expanduser().resolve(), arm=arm, rep=rep)


def _write_json_atomic(path: Path, payload: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
    )
    try:
        handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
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


def _read_state(paths: RunPaths) -> dict:
    if not paths.run_json.is_file():
        raise RunError(f"run state {paths.run_json} is missing; prepare the run first")
    return json.loads(paths.run_json.read_text(encoding="utf-8"))


def _write_state(paths: RunPaths, state: dict) -> None:
    state.setdefault("timestamps", {})
    state["timestamps"]["updated_utc"] = utcnow()
    _write_json_atomic(paths.run_json, state)


def _update_state(paths: RunPaths, **changes) -> dict:
    state = _read_state(paths)
    state.update(changes)
    _write_state(paths, state)
    return state


def _record_stage(
    paths: RunPaths,
    name: str,
    status: str,
    started: str,
    error: str | None = None,
) -> None:
    state = _read_state(paths)
    entry = {"name": name, "status": status, "started_utc": started, "ended_utc": utcnow()}
    if error:
        entry["error"] = error
    state.setdefault("stages", []).append(entry)
    _write_state(paths, state)


def _stage(paths: RunPaths, name: str, function):
    started = utcnow()
    try:
        result = function()
    except BaseException as exc:
        _record_stage(paths, name, "failed", started, f"{type(exc).__name__}: {exc}")
        raise
    _record_stage(paths, name, "ok", started)
    return result


def _normalize_home_files(home_files) -> list[tuple[Path, str]]:
    normalized = []
    for item in home_files:
        if isinstance(item, str):
            source_text, _, destination = item.partition(":")
            source = Path(source_text)
            destination = destination or source.name
        else:
            source, destination = item
            source = Path(source)
        text = str(destination)
        if text.startswith("/home/arm/"):
            text = text[len("/home/arm/"):]
        elif text.startswith("/"):
            raise RunError(f"home file destination must be below /home/arm, got {text!r}")
        relative = Path(text)
        if relative.is_absolute() or ".." in relative.parts:
            raise RunError(f"home file destination escapes /home/arm: {text!r}")
        normalized.append((source, relative.as_posix()))
    return normalized


def new_run(root: Path, arm: str, rep: int, home_files=()) -> RunPaths:
    """Create the run directory tree and initial state."""
    paths = run_paths(root, arm, rep)
    if paths.run_dir.exists():
        if paths.run_json.exists() or any(paths.run_dir.iterdir()):
            raise RunError(f"run directory {paths.run_dir} already exists and is not empty")
    paths.run_dir.mkdir(parents=True, exist_ok=True)
    for directory in (paths.workspace, paths.sessions, paths.home, paths.logs):
        directory.mkdir(parents=True, exist_ok=True)

    seeded = []
    for source, destination in _normalize_home_files(home_files):
        if not source.is_file():
            raise RunError(f"home file source {source} is not a file")
        target = paths.home / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        seeded.append(destination)

    state = {
        "schema": SCHEMA,
        "run_id": paths.run_id,
        "arm": arm,
        "rep": rep,
        "command": [],
        "isolation": {},
        "bundle": {},
        "timestamps": {"created_utc": utcnow(), "updated_utc": utcnow()},
        "launch": None,
        "probes": {},
        "freeze": None,
        "preflight": None,
        "stages": [],
        "status": "new",
        "home_files": seeded,
    }
    _write_state(paths, state)
    return paths


def prepare_run(
    paths: RunPaths,
    source: Path,
    recorded,
    manifest_path: Path | None = None,
) -> bundle_module.BundleStamp:
    """Copy and verify the frozen bundle, writing the per-file manifest."""

    def stage():
        stamp = bundle_module.prepare(
            source,
            paths.workspace,
            recorded,
            manifest_path=manifest_path or paths.bundle_manifest,
        )
        _update_state(paths, bundle=stamp.to_dict(), status="prepared")
        return stamp

    return _stage(paths, "prepare", stage)


def _write_control(paths: RunPaths) -> str:
    token = os.urandom(16).hex()
    control = paths.home / "probe-control.txt"
    control.write_text(token + "\n", encoding="utf-8")
    return token


def probe_run(
    paths: RunPaths,
    spec: isolation.IsolationSpec,
    host_root: Path,
    *,
    forbid=DEFAULT_FORBIDDEN,
    phase: str = "pre",
    extra_mounts=(),
) -> dict:
    """Run one probe, persist its report, and fail when it is not ``ok``."""

    def stage():
        _write_control(paths)
        report = isolation.probe(
            spec,
            paths.run_id,
            paths.workspace,
            paths.sessions,
            paths.home,
            host_root,
            forbid=forbid,
            extra_mounts=tuple(extra_mounts),
        )
        probes = {}
        if paths.probes_json.is_file():
            probes = json.loads(paths.probes_json.read_text(encoding="utf-8"))
        probes[phase] = report
        _write_json_atomic(paths.probes_json, probes)
        state = _read_state(paths)
        state.setdefault("probes", {})[phase] = {
            "ok": bool(report.get("ok")),
            "violations": report.get("violations", []),
            "control": report.get("control", {}),
        }
        _write_state(paths, state)
        if not report.get("ok"):
            violations = report.get("violations") or ["control invalid"]
            raise ProbeFailure(
                f"{phase} probe failed: {', '.join(str(item) for item in violations)}"
            )
        return report

    try:
        return _stage(paths, f"probe-{phase}", stage)
    except ProbeFailure:
        _update_state(paths, status="failed")
        raise


def launch_run(
    paths: RunPaths,
    spec: isolation.IsolationSpec,
    argv: list[str] | tuple[str, ...],
    wall_cap_s: float = 900.0,
    extra_mounts: tuple[tuple[Path, str, str], ...] = (),
) -> dict:
    """Launch the arm and record its clock; a nonzero exit is still a record."""

    def stage():
        state = _read_state(paths)
        _update_state(
            paths,
            command=[str(part) for part in argv],
            isolation={
                **spec.to_dict(),
                "reason": (
                    "docker --network none; no host repository mounted"
                    if spec.network == "none"
                    else f"docker network {spec.network} via proxy {spec.proxy}; "
                    "no host repository mounted"
                ),
                "docker_available": isolation.docker_available(spec.image),
            },
            status="launched",
        )
        result = launch(
            LaunchSpec(
                run_id=paths.run_id,
                workspace=paths.workspace,
                sessions=paths.sessions,
                home=paths.home,
                logs_dir=paths.logs,
                argv=[str(part) for part in argv],
                spec=spec,
                timeout_s=wall_cap_s,
                extra_mounts=tuple(extra_mounts),
            )
        )
        state = _read_state(paths)
        state["launch"] = result.to_dict()
        state["isolation"]["command"] = result.command
        _write_state(paths, state)
        return result.to_dict()

    return _stage(paths, "launch", stage)


def _parse_ts(text: str | None) -> datetime | None:
    if not text:
        return None
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _clock_check(launch_info: dict | None, accounting: session_module.Accounting) -> tuple[bool | None, str | None]:
    if not launch_info:
        return None, "no launch recorded"
    if accounting.first_record_ts is None or accounting.last_record_ts is None:
        return None, "no timestamped transcript records"
    first = _parse_ts(accounting.first_record_ts)
    last = _parse_ts(accounting.last_record_ts)
    start = _parse_ts(launch_info.get("start_utc"))
    end = _parse_ts(launch_info.get("end_utc"))
    if None in (first, last, start, end):
        return None, "unparsable clock values"
    slack = timedelta(seconds=CLOCK_SLACK_S)
    wall = float(launch_info.get("wall_clock_s") or 0.0)
    span = (last - first).total_seconds()
    reasons = []
    if first < start - slack:
        reasons.append("first record precedes launch start by more than 5 s")
    if last > end + slack:
        reasons.append("last record follows launch end by more than 5 s")
    if span > wall + CLOCK_SLACK_S:
        reasons.append("transcript span exceeds wall clock by more than 5 s")
    if reasons:
        return False, "; ".join(reasons)
    return True, None


def collect_run(paths: RunPaths) -> dict:
    """Account the session directory and write ``metrics.json``."""

    def stage():
        accounting = session_module.account(paths.sessions)
        state = _read_state(paths)
        launch_info = state.get("launch")
        metrics = accounting.to_dict()
        metrics["wall_clock_s"] = (launch_info or {}).get("wall_clock_s")
        metrics["start_utc"] = (launch_info or {}).get("start_utc")
        metrics["end_utc"] = (launch_info or {}).get("end_utc")
        first = _parse_ts(accounting.first_record_ts)
        last = _parse_ts(accounting.last_record_ts)
        metrics["transcript_span_s"] = (
            (last - first).total_seconds() if first and last else None
        )
        clock_ok, clock_reason = _clock_check(launch_info, accounting)
        metrics["clock_ok"] = clock_ok
        metrics["clock_reason"] = clock_reason
        _write_json_atomic(paths.metrics_json, metrics)
        state["metrics"] = {
            "reconciled": metrics["reconciled"],
            "complete": metrics["complete"],
            "clock_ok": clock_ok,
        }
        state["status"] = "collected"
        _write_state(paths, state)
        return metrics

    return _stage(paths, "collect", stage)


def freeze_run(paths: RunPaths) -> freeze_module.Freeze:
    """Freeze the arm's final workspace and record the digest."""

    def stage():
        state = _read_state(paths)
        bundle_digest = (state.get("bundle") or {}).get("workspace_digest")
        frozen = freeze_module.freeze(paths.run_dir, bundle_digest=bundle_digest)
        state["freeze"] = {
            "digest": frozen.digest,
            "files": frozen.files,
            "dirs": frozen.dirs,
            "symlinks": frozen.symlinks,
            "entries": frozen.entries,
            "harness_delta": frozen.harness_delta,
        }
        state["status"] = "frozen"
        _write_state(paths, state)
        return frozen

    return _stage(paths, "freeze", stage)


def preflight_run(paths: RunPaths, ci_script: Path) -> dict:
    """Run the refusal and its control in throwaway trees, then persist."""

    def stage():
        refusal = formal_refusal(ci_script)
        control = no_formal_control(ci_script)
        payload = refusal.to_dict()
        payload["control"] = control
        _write_json_atomic(paths.preflight_json, payload)
        state = _read_state(paths)
        state["preflight"] = {
            "refused": refusal.refused,
            "missing": refusal.missing,
            "control_ok": control["ok"],
        }
        _write_state(paths, state)
        if not refusal.refused or not control["ok"]:
            raise PreflightExpectationError(
                "preflight expectation failed: "
                f"refused={refusal.refused} control_ok={control['ok']}"
            )
        return payload

    try:
        return _stage(paths, "preflight", stage)
    except PreflightExpectationError:
        _update_state(paths, status="failed")
        raise


def dry_run(
    root: Path,
    arm: str = "stub",
    rep: int = 0,
    *,
    source: Path,
    recorded,
    image: str = isolation.DEFAULT_IMAGE,
    mechanism: str = "auto",
    wall_cap_s: float = 900.0,
    arm_argv: list[str] | tuple[str, ...] = ("python3", "/home/arm/stub_arm.py"),
    home_files=(),
    ci_script: Path,
    forbid=DEFAULT_FORBIDDEN,
) -> dict:
    """Compose prepare, probe, launch, collect, probe, freeze, preflight."""
    paths = new_run(root, arm, rep, home_files=home_files)
    try:
        prepare_run(paths, source, recorded)
        spec = isolation.select(mechanism, image)
        probe_run(
            paths,
            spec,
            host_root=Path(source).resolve().parent,
            forbid=forbid,
            phase="pre",
        )
        launch_run(paths, spec, arm_argv, wall_cap_s=wall_cap_s)
        collect_run(paths)
        probe_run(
            paths,
            spec,
            host_root=Path(source).resolve().parent,
            forbid=forbid,
            phase="post",
        )
        freeze_run(paths)
        preflight_run(paths, ci_script)
    except BaseException as exc:
        state = _read_state(paths)
        if state.get("status") != "failed":
            state["status"] = "failed"
            state.setdefault("errors", []).append(f"{type(exc).__name__}: {exc}")
            _write_state(paths, state)
        raise
    state = _update_state(paths, status="completed")
    return state
