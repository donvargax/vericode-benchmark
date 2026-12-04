#!/usr/bin/env bash
# Run the L1 corpus against `lake exe tessera-check`.
#
# Expected: 9 legal accepts, 10 illegal rejects, 6 malformed rejects.
# Run from anywhere; the script resolves its own directory and changes to
# reference/lean, where the Lake executable lives.
set -u

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/../.." && pwd)"
corpus="$repo_root/tests/lean/corpus"

cd "$repo_root/reference/lean" || exit 1

# Build once so `lake exe` below emits only the checker's own output.
if ! lake build tessera-check >/dev/null 2>&1; then
  echo "FAIL: lake build tessera-check failed"
  exit 1
fi

expected_legal=9
expected_illegal=10
expected_malformed=6

legal_ok=0
illegal_ok=0
malformed_ok=0
failed=0

check_legal() {
  local path="$1"
  local output status
  output="$(lake exe tessera-check "$path" 2>/dev/null)"
  status=$?
  if [ "$status" -eq 0 ] && [ "$output" = "accept" ]; then
    legal_ok=$((legal_ok + 1))
  else
    echo "FAIL legal $path: expected accept, got status $status and '$output'"
    failed=1
  fi
}

check_illegal() {
  local path="$1"
  local output status
  output="$(lake exe tessera-check "$path" 2>/dev/null)"
  status=$?
  if [ "$status" -eq 1 ] && [ "$output" = "reject" ]; then
    illegal_ok=$((illegal_ok + 1))
  else
    echo "FAIL illegal $path: expected reject, got status $status and '$output'"
    failed=1
  fi
}

check_malformed() {
  local path="$1"
  local output status
  output="$(lake exe tessera-check "$path" 2>/dev/null)"
  status=$?
  if [ "$status" -eq 1 ] && [ "$output" = "reject" ]; then
    malformed_ok=$((malformed_ok + 1))
  else
    echo "FAIL malformed $path: expected reject, got status $status and '$output'"
    failed=1
  fi
}

for path in "$corpus"/legal/*.jsonl; do
  check_legal "$path"
done
for path in "$corpus"/illegal/*.jsonl; do
  check_illegal "$path"
done
for path in "$corpus"/malformed/*.jsonl; do
  check_malformed "$path"
done

echo "legal:     $legal_ok/$expected_legal accepted"
echo "illegal:   $illegal_ok/$expected_illegal rejected"
echo "malformed: $malformed_ok/$expected_malformed rejected"

if [ "$legal_ok" -ne "$expected_legal" ] || \
   [ "$illegal_ok" -ne "$expected_illegal" ] || \
   [ "$malformed_ok" -ne "$expected_malformed" ]; then
  failed=1
fi

exit "$failed"
