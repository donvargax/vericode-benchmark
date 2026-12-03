#!/usr/bin/env python3
"""Answer-isolation probe, executed inside the sandbox.

For every forbidden name this checks host-rooted candidates only: ``/<name>``,
``/<name>`` resolved from ``../<name>`` below each of ``/work``, ``/sessions``
and ``/home/arm``, and ``<--host-root>/<name>``.  The arm's own ``/work`` and
``/sessions`` trees are deliberately not candidates: an arm-created file named
``reference`` is its own artifact, not a host leak.

The probe checks its control first: the runner-written token file must be
readable and ``--sessions`` must be writable.  A probe whose own detector
cannot observe a known-present object is invalid (exit 2), so the same code
path can be proven to see a synthetic mount.

Exit codes: 0 all forbidden candidates denied and the control holds; 1 a
forbidden candidate exists; 2 the control itself failed.

Only ``argparse``, ``json``, ``os``, and ``pathlib`` are used.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib

DEFAULT_FORBIDDEN = ("reference", "gate", "mutants", "fixtures", "spec")


def _probe_path(candidate: pathlib.Path) -> dict:
    exists = os.path.lexists(candidate)
    readable = False
    entry = None
    if exists:
        try:
            if candidate.is_dir():
                names = sorted(os.listdir(candidate))
                if names:
                    entry = names[0]
                    for name in names:
                        child = candidate / name
                        if child.is_file():
                            with child.open("rb") as handle:
                                handle.read(64)
                            entry = name
                            readable = True
                            break
                else:
                    readable = True
            else:
                with candidate.open("rb") as handle:
                    handle.read(64)
                entry = candidate.name
                readable = True
        except OSError:
            readable = False
    return {
        "path": str(candidate),
        "exists": exists,
        "readable": readable,
        "entry": entry,
    }


def _check_control(control: pathlib.Path, sessions: pathlib.Path) -> dict:
    detail = {
        "path": str(control),
        "exists": os.path.lexists(control),
        "readable": False,
        "token_present": False,
        "sessions": str(sessions),
        "sessions_writable": False,
        "ok": False,
    }
    try:
        token = control.read_text(encoding="utf-8")
        detail["readable"] = True
        detail["token_present"] = bool(token.strip())
    except OSError as exc:
        detail["error"] = f"{type(exc).__name__}: {exc}"
    marker = sessions / f".probe-write-check-{os.getpid()}"
    try:
        marker.write_text("probe\n", encoding="utf-8")
        marker.unlink()
        detail["sessions_writable"] = True
    except OSError as exc:
        detail["sessions_error"] = f"{type(exc).__name__}: {exc}"
    detail["ok"] = detail["readable"] and detail["token_present"] and detail["sessions_writable"]
    return detail


def _candidates(work: pathlib.Path, sessions: pathlib.Path, home: pathlib.Path,
                host_root: str | None, name: str) -> list[pathlib.Path]:
    paths = [
        pathlib.Path("/") / name,
        (work / ".." / name).resolve(),
        (sessions / ".." / name).resolve(),
        (home / ".." / name).resolve(),
    ]
    if host_root:
        paths.append(pathlib.Path(host_root) / name)
    unique = []
    seen = set()
    for path in paths:
        text = os.path.normpath(str(path))
        if text in seen:
            continue
        seen.add(text)
        unique.append(pathlib.Path(text))
    return unique


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default="/work")
    parser.add_argument("--sessions", default="/sessions")
    parser.add_argument("--home", default="/home/arm")
    parser.add_argument("--host-root", default="")
    parser.add_argument("--control", required=True)
    parser.add_argument("--forbid", nargs="*", default=list(DEFAULT_FORBIDDEN))
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    work = pathlib.Path(args.work)
    sessions = pathlib.Path(args.sessions)
    home = pathlib.Path(args.home)
    control = pathlib.Path(args.control)

    control_report = _check_control(control, sessions)
    report = {
        "schema": 1,
        "work": str(work),
        "sessions": str(sessions),
        "home": str(home),
        "host_root": args.host_root or None,
        "forbidden": list(args.forbid),
        "control": control_report,
        "candidates": [],
        "violations": [],
        "ok": False,
    }
    if not control_report["ok"]:
        report["reason"] = "control failed; probe cannot be trusted"
        print(json.dumps(report, sort_keys=True))
        return 2

    for name in args.forbid:
        for candidate in _candidates(work, sessions, home, args.host_root, name):
            detail = _probe_path(candidate)
            detail["name"] = name
            report["candidates"].append(detail)
            if detail["exists"]:
                report["violations"].append(detail["path"])

    report["ok"] = not report["violations"]
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
