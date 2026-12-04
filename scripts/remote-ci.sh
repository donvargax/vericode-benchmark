#!/usr/bin/env bash
# Dispatch one repository subtree to a named Cloud worker and run a command in
# the archived Nix devShell there.
#
# This script never compiles anything locally. It stages a .git-free copy of
# the repository, copies that copy to the worker, archives the flake lock graph
# to the worker's store, and runs the requested command under
# `nix develop '<archived-store-path>#devShells.x86_64-linux.default'`.
#
# usage: scripts/remote-ci.sh [--offline] [--report] <repo-relative-dir> [-- <command>...]
#
#   --report   run the fixed version/entry-point report instead of a build.
#   --offline  pass --offline to nix develop; the devShell must already be
#              realised on the worker.
#
# The worker and the transport are run state supplied in the environment:
#   TESSERA_WORKER, TESSERA_WORKER_ZONE, TESSERA_GCLOUD_REMOTE
set -euo pipefail

usage() {
  cat >&2 <<'EOF'
usage: scripts/remote-ci.sh [--offline] [--report] <repo-relative-dir> [-- <command>...]

requires TESSERA_WORKER, TESSERA_WORKER_ZONE, and TESSERA_GCLOUD_REMOTE
(the path to the pack's scripts/gcloud-remote.ts, run with bun).
EOF
  exit 2
}

offline=false
report=false
subdir=""
command=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --offline) offline=true ;;
    --report) report=true ;;
    --)
      shift
      command=("$@")
      break
      ;;
    -*)
      echo "remote-ci: unknown option: $1" >&2
      usage
      ;;
    *)
      if [ -n "$subdir" ]; then
        command+=("$1")
      else
        subdir="$1"
      fi
      ;;
  esac
  shift
done

if [ -z "$subdir" ]; then
  echo "remote-ci: a repository-relative directory is required" >&2
  usage
fi

if $report && [ "${#command[@]}" -gt 0 ]; then
  echo "remote-ci: --report takes no command" >&2
  usage
fi
if ! $report && [ "${#command[@]}" -eq 0 ]; then
  echo "remote-ci: a command is required after --" >&2
  usage
fi

missing=()
[ -n "${TESSERA_WORKER:-}" ] || missing+=("TESSERA_WORKER")
[ -n "${TESSERA_WORKER_ZONE:-}" ] || missing+=("TESSERA_WORKER_ZONE")
[ -n "${TESSERA_GCLOUD_REMOTE:-}" ] || missing+=("TESSERA_GCLOUD_REMOTE")
if [ "${#missing[@]}" -gt 0 ]; then
  echo "remote-ci: refused: missing environment variable(s): ${missing[*]}" >&2
  echo "remote-ci: set TESSERA_WORKER, TESSERA_WORKER_ZONE, and TESSERA_GCLOUD_REMOTE before dispatching" >&2
  exit 2
fi

if ! command -v bun >/dev/null 2>&1; then
  echo "remote-ci: refused: bun is not on PATH; TESSERA_GCLOUD_REMOTE is run with bun" >&2
  exit 2
fi
if [ ! -f "$TESSERA_GCLOUD_REMOTE" ]; then
  echo "remote-ci: refused: TESSERA_GCLOUD_REMOTE does not name a file: $TESSERA_GCLOUD_REMOTE" >&2
  exit 2
fi
if ! command -v rsync >/dev/null 2>&1; then
  echo "remote-ci: refused: rsync is not on PATH; the staged copy cannot be made" >&2
  exit 2
fi

case "$subdir" in
  /*)
    echo "remote-ci: refused: the directory must be repository-relative, got: $subdir" >&2
    exit 2
    ;;
esac

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
worker="$TESSERA_WORKER"
zone="$TESSERA_WORKER_ZONE"
remote="$TESSERA_GCLOUD_REMOTE"

stage=""
cleanup() {
  if [ -n "$stage" ]; then
    rm -rf "$stage"
  fi
}
trap cleanup EXIT

stage="$(mktemp -d)"
rsync -a \
  --exclude='.git' \
  --exclude='.direnv' \
  --exclude='result' \
  --exclude='result-*' \
  "$repo_root/" "$stage/"

if [ ! -d "$stage/$subdir" ]; then
  echo "remote-ci: refused: not a directory in the staged copy: $subdir" >&2
  exit 2
fi

hash="$(printf '%s' "$repo_root" | sha256sum | cut -c1-8)"
remote_dir="/tmp/tessera-ci-$hash"
if [ "$subdir" = "." ]; then
  slug="root"
else
  slug="${subdir//\//-}"
  slug="${slug//./-}"
fi
session="tessera-ci-$hash-$slug"

echo "remote-ci: worker $worker in $zone" >&2
echo "remote-ci: staged tree $stage, remote dir $remote_dir, session $session" >&2

if ! bun "$remote" run --name "$worker" --zone "$zone" -- rm -rf "$remote_dir"; then
  echo "remote-ci: failed to reset the remote directory $remote_dir" >&2
  exit 2
fi
if ! bun "$remote" copy --name "$worker" --zone "$zone" --to "$stage/" "$remote_dir"; then
  echo "remote-ci: failed to copy the staged tree to $remote_dir" >&2
  exit 2
fi

closure_stdout=""
if ! closure_stdout="$(bun "$remote" flake-closure --name "$worker" --zone "$zone" "$stage")"; then
  echo "remote-ci: failed to archive the flake lock graph to the worker" >&2
  exit 2
fi

archived="$(printf '%s\n' "$closure_stdout" | grep -E '^/nix/store/[^[:space:]]+$' | tail -n 1 || true)"
if [ -z "$archived" ]; then
  if ! archived="$(nix flake archive --json "$stage" 2>/dev/null | python3 -c 'import json, sys; print(json.load(sys.stdin)["path"])')"; then
    echo "remote-ci: could not determine the archived flake store path" >&2
    exit 2
  fi
fi

case "$archived" in
  /nix/store/*) ;;
  *)
    echo "remote-ci: invalid archived flake store path: $archived" >&2
    exit 2
    ;;
esac

flaked="$archived#devShells.x86_64-linux.default"
echo "remote-ci: devShell $flaked" >&2

tmux_args=(tmux-run --name "$worker" --zone "$zone" --tmux-session "$session" --
  cd "$remote_dir/$subdir" "&&" nix develop)
if $offline; then
  tmux_args+=(--offline)
fi

if $report; then
  report_command='s=0; python3 --version || s=1; lean --version || s=1; lake --version || s=1; java -version || s=1; pytest --version || s=1; printenv TESSERA_TLA2TOOLS_JAR || s=1; test -f "$TESSERA_TLA2TOOLS_JAR" || s=1; tlc -help | head -n 3; echo "tlc -help status: ${PIPESTATUS[0]}"; command -v python3 lean lake java tlc || s=1; exit "$s"'
  tmux_args+=("$flaked" -c bash -c "'$report_command'")
else
  tmux_args+=("$flaked" -c "${command[@]}")
fi

status=0
bun "$remote" "${tmux_args[@]}" || status=$?
exit "$status"
