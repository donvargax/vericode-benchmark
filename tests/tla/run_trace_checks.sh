#!/usr/bin/env bash
# Run the TLA+ model checks and every trace row through TLC.
#
# Invoked only through scripts/remote-ci.sh from the repository root:
#   bash scripts/remote-ci.sh . -- bash tests/tla/run_trace_checks.sh
#
# Each row prints "row exit=<observed> expected=<expected> <reason>".  A row
# matches only when the exit code, the expected output token, the deadlock
# cursor (for protocol-illegal rows), the distinct-state count (for legal
# rows), and the named-assumption line (for every row carrying a named
# assumption, including the malformed row's `TraceShape`) all agree
# with tests/tla/trace_manifest.json.  The named-assumption check resolves
# the row's `ASSUME` line from reference/tla/Trace.tla at run time.  TLC
# writes its meta directory under the spec directory; a fresh -metadir per
# invocation avoids the same-second collision observed on the worker.
set -uo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$root"

manifest="$root/tests/tla/trace_manifest.json"
if [ ! -f "$manifest" ]; then
  echo "run_trace_checks: missing manifest: $manifest" >&2
  exit 1
fi

# Optional comma-separated row filter, for focused diagnosis; the gate runs
# the whole manifest when no argument is given.
row_filter="${1:-}"

rows="$(python3 - "$manifest" "$row_filter" <<'PY'
import json
import sys

wanted = set(sys.argv[2].split(",")) if sys.argv[2] else None
with open(sys.argv[1], "r", encoding="utf-8") as handle:
    manifest = json.load(handle)
for row in manifest["rows"]:
    if wanted is not None and row["row"] not in wanted:
        continue
    print("\x1f".join([
        row["row"],
        row["spec"],
        row["cfg"],
        str(row["expected_exit"]),
        row["expected_token"],
        str(row.get("mutated_index") or ""),
        str(row.get("expected_distinct_states") or ""),
        str(row.get("property") or ""),
    ]))
PY
)" || { echo "run_trace_checks: could not read the manifest" >&2; exit 1; }

failures=0
while IFS=$'\x1f' read -r row spec cfg expected_exit expected_token mutated_index expected_states property; do
  [ -n "$row" ] || continue
  cfg_path="$root/$cfg"
  if [ ! -f "$cfg_path" ]; then
    printf '%s exit=missing expected=%s missing cfg %s\n' "$row" "$expected_exit" "$cfg"
    failures=$((failures + 1))
    continue
  fi

  meta_dir="$(mktemp -d)"
  output=""
  if output="$(cd "$root/reference/tla" && tlc -metadir "$meta_dir" -config "$cfg_path" "$spec" 2>&1)"; then
    code=0
  else
    code=$?
  fi
  rm -rf "$meta_dir" "$root/reference/tla/states"

  timing="$(printf '%s' "$output" | grep -oE 'Finished in ([0-9]+min )?[0-9]+s' | tail -n 1 || true)"
  reason=""
  ok=1
  if [ "$code" -ne "$expected_exit" ]; then
    ok=0
    reason="exit mismatch"
  elif ! printf '%s' "$output" | grep -Fq -- "$expected_token"; then
    ok=0
    reason="token '$expected_token' not found"
  fi

  if [ "$ok" -eq 1 ] && [ -n "$mutated_index" ]; then
    if ! printf '%s' "$output" | grep -Eq "pc = ${mutated_index}([^0-9]|$)"; then
      ok=0
      reason="deadlock cursor pc = $mutated_index not found"
    fi
  fi

  if [ "$ok" -eq 1 ] && [ -n "$property" ]; then
    if [ "$property" = "TraceShape" ]; then
      pattern="^ASSUME TraceShape$"
    else
      pattern="^ASSUME CheckProperties => ${property}$"
    fi
    prop_line="$(grep -nE "$pattern" "$root/reference/tla/Trace.tla" | head -n1 | cut -d: -f1)"
    if [ -z "$prop_line" ] || ! printf '%s' "$output" | grep -Eq "Assumption line ${prop_line}([^0-9]|$)"; then
      ok=0
      reason="assumption line for '$property' not found"
    fi
  fi

  if [ "$ok" -eq 1 ] && [ -n "$expected_states" ]; then
    distinct="$(printf '%s' "$output" | grep -oE '[0-9]+ distinct states found' | head -n 1 | grep -oE '^[0-9]+' || true)"
    if [ "$distinct" != "$expected_states" ]; then
      ok=0
      reason="distinct states '$distinct' != expected $expected_states"
    fi
  fi

  if [ "$ok" -eq 1 ]; then
    printf '%s exit=%s expected=%s ok %s\n' "$row" "$code" "$expected_exit" "$timing"
  else
    printf '%s exit=%s expected=%s FAIL: %s %s\n' "$row" "$code" "$expected_exit" "$reason" "$timing"
    printf '%s\n' "$output" | sed 's/^/    /'
    failures=$((failures + 1))
  fi
done <<< "$rows"

if [ "$failures" -ne 0 ]; then
  echo "run_trace_checks: $failures row(s) did not match the manifest" >&2
  exit 1
fi
echo "run_trace_checks: all rows match the manifest"
exit 0
