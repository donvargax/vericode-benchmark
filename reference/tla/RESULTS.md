# Tessera TLA+ results

Base revision: `ae2e80d` (`ae2e80dfadaac726ea51ebfe12e839cf43861327`).

Toolchain: tlaplus 1.7.4 (TLC 2.19 of 08 August 2024), as pinned by
`flake.nix` / `flake.lock`.  Every TLC run below was executed through
`scripts/remote-ci.sh` in the archived devShell.

## Model-check constants

`Cells={c0,c1}`, `Keys={k0}`, `Values={old,new}`, `Txns={T1,T2}`, `Slots=1`,
`Epochs={0,1}`, `ReadTs={1,10}`, `B=2000`, `W=8`.

`Tessera.cfg` checks `SPECIFICATION Spec` with
`P1_DecisionAgreement P2_AppliedOnce P3_ReadVisibility P3_NoValueUnderBarrier
P4_NoAbortedVisible P5_Enabled P6_NoStaleMutation P7_AppliedIdentity`.
`TesseraLiveness.cfg` checks `SPECIFICATION SpecFaultFree` with
`PROPERTIES P2_EventuallyApplied P5_Progress`.

The model fixes one deterministic write set per transaction and cell,
collapses a read snapshot to the visible versions and a checked barrier
verdict, uses unique monotone commit timestamps, and narrows strong fairness
to the concrete resolution and application actions. The liveness-only
instance uses one transaction (`Txns={T1}`).

## Model check (`Tessera.cfg`)

- Command: `tlc -config Tessera.cfg Tessera.tla` from `reference/tla`.
- Exit: 0.
- Output: `Model checking completed. No error has been found.`
- States: 79,436,088 generated, 7,125,078 distinct; complete graph, depth 28.
- Runtime: 4min44s (final-byte standalone run); the in-gate
  `bash scripts/ci.sh` rerun on the same bytes finished in 4min35s with the
  same state counts.
- TLC reported its standard fingerprint-collision estimate for the
  distinct-state set: `calculated (optimistic) = 2.8E-5` on each run, while
  `based on the actual fingerprints` is per-run sampling and varied across
  reruns (samples 1.2E-6, 1.9E-6, 2.2E-6); the runs still completed with
  exit 0.
- Outcome: all eight named invariants passed.

## Liveness (`TesseraLiveness.cfg`)

The liveness instance is the smallest one that still exercises two-cell
eventual application and eventual decision: `Txns={T1}` with
`Cells={c0,c1}`, `Keys={k0}`, `Values={old,new}`, `Slots=1`,
`Epochs={0,1}`, `ReadTs={1,10}`, `B=2000`, `W=8`.  The A1 invariant run
keeps S1's larger `Txns={T1,T2}` instance.  Multi-transaction single-slot
contention is covered by the legal T1 trace's `TraceP5Bound`.

- Command: `tlc -config TesseraLiveness.cfg Tessera.tla` from `reference/tla`.
- Exit: 0.
- Output: `Model checking completed. No error has been found.`
- States: 6,201 generated, 1,090 distinct; the temporal check covers 3,270
  total distinct states in 3 implication branches.
- Runtime: 6s (whole TLC invocation 6s).
- Outcome: `P2_EventuallyApplied` and `P5_Progress` both passed under
  `SpecFaultFree` and the per-action strong fairness.
- TLC printed its standard fingerprint-collision estimate; exit 0.

### Two-transaction liveness limit

A two-transaction liveness instance is not carried, because its per-action
strong-fairness check exceeds the 10-minute cap.  Measured on the final
`Tessera.tla`:

- Reduced fault-free constants: `Cells={c0}`, `Keys={k0}`,
  `Values={old,new}`, `Txns={T1,T2}`, `Slots=1`, `Epochs={0}`,
  `ReadTs={1}`, `B=2000`, `W=8`, `SPECIFICATION SpecFaultFree`,
  `PROPERTIES P2_EventuallyApplied P5_Progress`.  TLC printed
  `Implied-temporal checking--satisfiability problem has 4 branches` and
  `Checking 4 branches of temporal properties for the current state space
  with 26164 total distinct states`; the temporal phase reported
  `Finished checking temporal properties in 13min 17s`.  Exploration
  continued to 59,532 total distinct states, and the invocation exceeded the
  7-minute client bound while still running at 4.8 GB RSS (no OOM).
- Frozen constants with two transactions (`Cells={c0,c1}`, `Epochs={0,1}`,
  `ReadTs={1,10}`): the per-action strong-fairness product (24 fairness
  atoms) OOM'd at 13.8 GB after 2m06s, against a 34,749-state
  no-fairness graph.

Conclusion: the two-transaction per-action-SF check exceeds the 10-minute
cap even at the reduced constants, since the temporal phase alone is over
13 minutes.  The one-transaction run is the carried liveness evidence;
two-cell eventual application is additionally covered by `legal_c1` and
A1's `P2_AppliedOnce`.

## Trace matrix (`tests/tla/trace_manifest.json`)

The runner `tests/tla/run_trace_checks.sh` runs the two model rows and every
trace row, and checks the expected exit code, the expected token, the
deadlock cursor for protocol-illegal rows, `Len(Trace)+1` distinct states for
legal rows, and the named-assumption line for rows carrying a named
assumption.  Each row uses a fresh TLC meta directory.

The whole-matrix run (`tests/tla/run_trace_checks.sh` over the manifest)
exited 0 with every row matching: 20 trace rows plus the model and liveness
rows.  The final-byte matrix run took 5min21s wall time, of which the
repeated model check was 4min41s and the liveness check 6s; every trace row
finished in 00s (TLC reported the same for its one deterministic path).

| Row | `Len(Trace)` | Expected | Observed |
| --- | --- | --- | --- |
| legal_c1 | 29 | exit 0, 30 distinct | exit 0, 30 distinct, 00s |
| legal_c2 | 25 | exit 0, 26 distinct | exit 0, 26 distinct, 00s |
| legal_t1 | 16 | exit 0, 17 distinct | exit 0, 17 distinct, 00s |
| legal_t3 | 18 | exit 0, 19 distinct | exit 0, 19 distinct, 00s |
| legal_t5_zombie | 10 | exit 0, 11 distinct | exit 0, 11 distinct, 00s |
| illegal_conflicting_decision | 30 | exit 11, `pc = 18` | exit 11, `pc = 18`, 00s |
| illegal_barrier_read | 18 | exit 11, `pc = 8` | exit 11, `pc = 8`, 00s |
| illegal_abort_apply | 29 | exit 11, `pc = 18` | exit 11, `pc = 18`, 00s |
| illegal_stale_epoch | 10 | exit 11, `pc = 10` | exit 11, `pc = 10`, 00s |
| illegal_duplicate_apply | 30 | exit 11, `pc = 27` | exit 11, `pc = 27`, 00s |
| illegal_t5_read_past | 11 | exit 11, `pc = 10` | exit 11, `pc = 10`, 00s |
| illegal_no_commit | 17 | exit 10, `TraceP8` | exit 10, `TraceP8`, 00s |
| illegal_no_commit_control | 17 | exit 0 | exit 0, 00s |
| illegal_no_vote_commit | 17 | exit 10, `TraceP8` | exit 10, `TraceP8`, 00s |
| illegal_no_vote_commit_control | 17 | exit 0 | exit 0, 00s |
| illegal_starvation | 2006 | exit 10, `TraceP5Bound` | exit 10, `TraceP5Bound`, 00s |
| illegal_starvation_control | 2006 | exit 0 | exit 0, 00s |
| illegal_incomplete_recovery | 26 | exit 10, `TraceP2Complete` | exit 10, `TraceP2Complete`, 00s |
| illegal_incomplete_recovery_control | 26 | exit 0 | exit 0, 00s |
| illegal_malformed | 25 | exit 10, `TraceShape` | exit 10, `TraceShape`, 00s |

## Outcome

`reference/tla` builds and checks under TLC.  A1 exits 0 with all named
invariants; A2 exits 0 with both temporal properties; the whole trace matrix
exits 0 with every expected acceptance and rejection at its documented
cursor/property; the malformed row fails `TraceShape` while the semantic
rows fail at the protocol or named property; the `CheckProperties = FALSE`
controls accept the property-illegal rows.  The named-assumption check
resolves each property row's `ASSUME` line from `Trace.tla` and requires
TLC's `Assumption line <n>` for it, so `illegal_no_vote_commit` is rejected
at `TraceP8` rather than at an unrelated assumption.  The local pytest suite
passes and `bash scripts/ci.sh` reports `ci: all checks passed`.

Residual limitations: TLC reported its standard fingerprint-collision
estimate on the two large runs (exit 0 both times), and the model check is a
7.1M-distinct-state graph, larger than the initial small-graph target
expectation but inside the 10-minute cap.  The liveness check uses the
smaller `Txns={T1}` instance recorded above; the A1 instance remains
`Txns={T1,T2}`.  The two-transaction liveness instance is a measured
state-space limit, not a passing check: the reduced fault-free constants
need 13min17s in the temporal phase over 26,164 total distinct states and
keep exploring to 59,532, and the frozen two-transaction constants OOM at
13.8 GB.  The 2 GB memory figure was not instrumented: TLC ran with its
default 13.8 GB heap and the completed runs exited 0; only the 10-minute
time cap and the reported state counts are measured.
