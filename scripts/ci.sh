#!/usr/bin/env bash
# The repository gate: run the Python suite locally, then dispatch every formal
# tree to the named Cloud worker. Formal tools never run on this machine.
#
# usage: bash scripts/ci.sh
#
# Requires TESSERA_WORKER, TESSERA_WORKER_ZONE, and TESSERA_GCLOUD_REMOTE when
# a formal tree is present; refuses nonzero otherwise.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
cd "$repo_root"

# (0) Name the local interpreter this run uses, before anything else.
if ! command -v python3 >/dev/null 2>&1; then
  echo "ci: python3 is not on PATH; the local Python suite cannot run" >&2
  echo "ci: install Python 3.12 with pytest, or enter an environment that provides them" >&2
  exit 1
fi
python_bin="$(command -v python3)"
echo "ci: local python: $("$python_bin" --version 2>&1) ($python_bin)"

# (1) Run the local Python suite.
test_files="$(find . \( -path ./.git -o -path ./.direnv -o -path ./.lake \) -prune -o -type f -name 'test_*.py' -print)"
if [ -z "$test_files" ]; then
  echo "ci: no Python tests found (no test_*.py outside .git); skipping the local suite"
else
  if "$python_bin" -m pytest --version >/dev/null 2>&1; then
    echo "ci: running the local Python suite with: python3 -m pytest -q"
    if ! "$python_bin" -m pytest -q; then
      echo "ci: python tests failed" >&2
      exit 1
    fi
  elif command -v pytest >/dev/null 2>&1; then
    echo "ci: running the local Python suite with: pytest -q"
    if ! pytest -q; then
      echo "ci: python tests failed" >&2
      exit 1
    fi
  else
    echo "ci: pytest is not available (neither 'python3 -m pytest' nor 'pytest' on PATH)" >&2
    echo "ci: install pytest for $python_bin before running the gate" >&2
    exit 1
  fi
fi

# (2) Detect formal directories by existence. A formal directory makes the gate
# refuse without a worker even when it carries no build marker; the marker only
# decides whether a build is dispatched.
formal_dirs=()
for dir in reference/lean reference/tla bundle/lean bundle/tla; do
  if [ -d "$dir" ]; then
    formal_dirs+=("$dir")
  fi
done

if [ "${#formal_dirs[@]}" -eq 0 ]; then
  echo "ci: no formal directories found (none of reference/lean, reference/tla, bundle/lean, bundle/tla exists)"
  exit 0
fi

# (3) A formal directory without the dispatch environment is refused; nothing
# is compiled here.
missing=()
[ -n "${TESSERA_WORKER:-}" ] || missing+=("TESSERA_WORKER")
[ -n "${TESSERA_WORKER_ZONE:-}" ] || missing+=("TESSERA_WORKER_ZONE")
[ -n "${TESSERA_GCLOUD_REMOTE:-}" ] || missing+=("TESSERA_GCLOUD_REMOTE")
if [ "${#missing[@]}" -gt 0 ]; then
  echo "ci: refused: a formal directory is present but these environment variables are unset: ${missing[*]}" >&2
  echo "ci: refused: never run lake, tlc, nix build, or a building nix develop on the development machine" >&2
  echo "ci: refused: set TESSERA_WORKER, TESSERA_WORKER_ZONE, and TESSERA_GCLOUD_REMOTE, or dispatch with scripts/remote-ci.sh" >&2
  exit 1
fi

remote_ci="$script_dir/remote-ci.sh"

# (4) Report the remote environment for each formal directory, then dispatch
# the build only where a project marker exists.
for tree in "${formal_dirs[@]}"; do
  echo "ci: formal directory $tree: remote environment report"
  if ! bash "$remote_ci" --report "$tree"; then
    echo "ci: build failed: remote version report failed for $tree" >&2
    exit 1
  fi
  if [ -f "$tree/lakefile.toml" ] || [ -f "$tree/lakefile.lean" ]; then
    echo "ci: formal directory $tree: lake build"
    if ! bash "$remote_ci" "$tree" -- lake build; then
      echo "ci: build failed: lake build in $tree" >&2
      exit 1
    fi
  elif [ -f "$tree/Tessera.cfg" ]; then
    echo "ci: formal directory $tree: tlc -config Tessera.cfg Tessera.tla"
    if ! bash "$remote_ci" "$tree" -- tlc -config Tessera.cfg Tessera.tla; then
      echo "ci: build failed: tlc in $tree" >&2
      exit 1
    fi
  else
    echo "ci: formal directory $tree has no build marker; no build dispatched"
  fi
done

echo "ci: all checks passed"
