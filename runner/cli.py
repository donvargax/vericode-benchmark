"""Command line for the isolation and measurement runner.

Exit codes: 0 completed, 2 refused (bundle, isolation, or run layout),
3 reconciliation or evidence-integrity failure, 4 probe failure,
5 preflight expectation failure, 1 any other error.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

from . import bundle as bundle_module
from . import freeze as freeze_module
from . import isolation
launch_module = importlib.import_module("runner.launch")
from . import run as run_module
from .score import ScoreRefused, run_scorer

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = REPO_ROOT / "bundle"
DEFAULT_RECORDED = REPO_ROOT / "tests" / "bundle" / "bundle.sha256"
DEFAULT_CI_SCRIPT = REPO_ROOT / "scripts" / "ci.sh"


def _add_run_arguments(parser: argparse.ArgumentParser, *, required_root: bool = True) -> None:
    parser.add_argument("--run-root", type=Path, required=required_root)
    parser.add_argument("--arm", required=True)
    parser.add_argument("--rep", type=int, default=0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="runner", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    prepare = sub.add_parser("prepare", help="copy and verify the frozen bundle")
    _add_run_arguments(prepare)
    prepare.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    prepare.add_argument("--recorded", type=Path, default=DEFAULT_RECORDED)
    prepare.add_argument(
        "--home-file",
        action="append",
        default=[],
        metavar="SRC[:DEST]",
        help="seed a file into /home/arm (DEST defaults to the source basename)",
    )

    probe = sub.add_parser("probe", help="run the answer-isolation probe")
    _add_run_arguments(probe)
    probe.add_argument("--host-root", type=Path, default=REPO_ROOT)
    probe.add_argument("--phase", choices=("pre", "post"), default="pre")
    probe.add_argument("--image", default=isolation.DEFAULT_IMAGE)
    probe.add_argument("--forbid", nargs="*", default=list(run_module.DEFAULT_FORBIDDEN))

    launch = sub.add_parser("launch", help="launch the arm inside the sandbox")
    _add_run_arguments(launch)
    launch.add_argument("--image", default=isolation.DEFAULT_IMAGE)
    launch.add_argument("--wall-cap", type=float, default=900.0)
    launch.add_argument("--network", default="none", help="docker network for the arm")
    launch.add_argument("--proxy", default=None, help="HTTPS proxy URL inside that network")
    launch.add_argument(
        "--login-file",
        type=Path,
        action="append",
        default=[],
        help="host path of an opencode login file to mount read-write; repeat "
        "with one --login-dest each, in order",
    )
    launch.add_argument(
        "--login-dest",
        action="append",
        default=[],
        help="container path the matching login file is mounted at "
        f"(one file defaults to {launch_module.DEFAULT_LOGIN_DEST})",
    )
    launch.add_argument(
        "--opencode",
        metavar="PROMPT_FILE",
        default=None,
        help="run opencode headless on the prompt file (a path inside /home/arm) "
        "instead of the given argv",
    )
    launch.add_argument("--model", default=launch_module.DEFAULT_MODEL)
    launch.add_argument("argv", nargs=argparse.REMAINDER)

    collect = sub.add_parser("collect", help="account the session JSONL files")
    _add_run_arguments(collect)

    freeze = sub.add_parser("freeze", help="freeze the final workspace")
    _add_run_arguments(freeze)

    score = sub.add_parser("score", help="run a scorer after verifying the freeze")
    _add_run_arguments(score)
    score.add_argument("argv", nargs=argparse.REMAINDER)

    preflight = sub.add_parser("preflight", help="prove the remote-only refusal")
    _add_run_arguments(preflight)
    preflight.add_argument("--ci-script", type=Path, default=DEFAULT_CI_SCRIPT)

    dry = sub.add_parser("dry-run", help="compose every non-scoring stage")
    _add_run_arguments(dry)
    dry.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    dry.add_argument("--recorded", type=Path, default=DEFAULT_RECORDED)
    dry.add_argument("--image", default=isolation.DEFAULT_IMAGE)
    dry.add_argument("--mechanism", default="auto")
    dry.add_argument("--wall-cap", type=float, default=900.0)
    dry.add_argument("--ci-script", type=Path, default=DEFAULT_CI_SCRIPT)
    dry.add_argument("--forbid", nargs="*", default=list(run_module.DEFAULT_FORBIDDEN))
    dry.add_argument(
        "--home-file",
        action="append",
        default=[],
        metavar="SRC[:DEST]",
        help="seed a file into /home/arm (DEST defaults to the source basename)",
    )
    dry.add_argument("argv", nargs=argparse.REMAINDER)

    return parser


def _split_remainder(values: list[str] | None) -> list[str]:
    remaining = list(values or [])
    if remaining and remaining[0] == "--":
        remaining = remaining[1:]
    return remaining


def _paths(args) -> run_module.RunPaths:
    return run_module.run_paths(args.run_root, args.arm, args.rep)


def _spec(args) -> isolation.IsolationSpec:
    return isolation.select(
        getattr(args, "mechanism", "auto"),
        args.image,
        network=getattr(args, "network", "none"),
        proxy=getattr(args, "proxy", None),
    )


def _dispatch(args) -> int:
    command = args.command
    if command == "prepare":
        paths = run_module.run_paths(args.run_root, args.arm, args.rep)
        if not paths.run_json.exists():
            paths = run_module.new_run(
                args.run_root, args.arm, args.rep, home_files=args.home_file
            )
        stamp = run_module.prepare_run(paths, args.source, args.recorded)
        print(json.dumps(stamp.to_dict(), sort_keys=True))
        return 0
    if command == "probe":
        paths = _paths(args)
        report = run_module.probe_run(
            paths,
            _spec(args),
            host_root=args.host_root,
            forbid=tuple(args.forbid),
            phase=args.phase,
        )
        print(json.dumps(report, sort_keys=True))
        return 0
    if command == "launch":
        paths = _paths(args)
        argv = _split_remainder(args.argv)
        if args.opencode:
            argv = launch_module.opencode_argv(args.opencode, args.model)
        dests = args.login_dest or [launch_module.DEFAULT_LOGIN_DEST] * min(
            len(args.login_file), 1
        )
        if len(dests) != len(args.login_file):
            raise run_module.RunError("give one --login-dest per --login-file")
        mounts = ()
        for host_file, dest in zip(args.login_file, dests):
            mounts += launch_module.login_mounts(paths.home, host_file, dest)
        result = run_module.launch_run(
            paths, _spec(args), argv, wall_cap_s=args.wall_cap, extra_mounts=mounts
        )
        print(json.dumps(result, sort_keys=True))
        return 0
    if command == "collect":
        metrics = run_module.collect_run(_paths(args))
        print(json.dumps(metrics, sort_keys=True))
        return 0 if metrics["reconciled"] is not False else 3
    if command == "freeze":
        frozen = run_module.freeze_run(_paths(args))
        print(json.dumps(frozen.to_dict(), sort_keys=True))
        return 0
    if command == "score":
        paths = _paths(args)
        result = run_scorer(paths.run_dir, _split_remainder(args.argv))
        print(json.dumps(result.to_dict(), sort_keys=True))
        if result.post_score_mutated:
            return 3
        return 0 if result.exit_code == 0 else 3
    if command == "preflight":
        payload = run_module.preflight_run(_paths(args), args.ci_script)
        print(json.dumps(payload, sort_keys=True))
        return 0
    if command == "dry-run":
        argv = _split_remainder(args.argv) or ["python3", "/home/arm/stub_arm.py"]
        state = run_module.dry_run(
            args.run_root,
            args.arm,
            args.rep,
            source=args.source,
            recorded=args.recorded,
            image=args.image,
            mechanism=args.mechanism,
            wall_cap_s=args.wall_cap,
            arm_argv=argv,
            home_files=args.home_file,
            ci_script=args.ci_script,
            forbid=tuple(args.forbid),
        )
        print(json.dumps(state, indent=2, sort_keys=True))
        metrics = (state.get("metrics") or {})
        if metrics.get("reconciled") is False:
            return 3
        return 0
    raise SystemExit(f"runner: unknown command {command}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _dispatch(args)
    except (
        bundle_module.BundleError,
        isolation.IsolationUnavailable,
        run_module.RunError,
    ) as exc:
        print(f"runner: refused: {exc}", file=sys.stderr)
        return 2
    except run_module.ProbeFailure as exc:
        print(f"runner: probe failed: {exc}", file=sys.stderr)
        return 4
    except run_module.PreflightExpectationError as exc:
        print(f"runner: preflight failed: {exc}", file=sys.stderr)
        return 5
    except (ScoreRefused, freeze_module.FreezeViolation) as exc:
        print(f"runner: evidence failure: {exc}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # boundary conversion, with the exception named
        print(f"runner: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


__all__ = ["build_parser", "main"]
