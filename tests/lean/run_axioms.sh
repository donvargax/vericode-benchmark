#!/usr/bin/env bash
# Run the L1 axiom report in one dispatch: build, then print the axioms.
#
# `scripts/remote-ci.sh` wipes and recopies the remote tree per call, so a
# separate `lake env lean Axioms.lean` dispatch would have no `.olean` files.
# Run from anywhere; the script resolves its own directory and changes to
# reference/lean, where the Lake library and Axioms.lean live.
set -u

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/../.." && pwd)"

cd "$repo_root/reference/lean" || exit 1

if ! lake build >/dev/null 2>&1; then
  echo "FAIL: lake build failed"
  exit 1
fi

exec lake env lean Axioms.lean
