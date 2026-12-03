# Tessera TLA+ interface

`reference/tla` is an independent TLA+ model of the frozen Tessera contract
(`spec/SEMANTICS.md`, `spec/PROTOCOL.md`).  `Tessera.tla` is the free-running
model; `Trace.tla` is the public-trace wrapper; `TraceData.tla` is generated
from the checked-in canonical traces by `tests/tla/gen_trace_data.py`.

The action vocabulary is the closed trace vocabulary of `harness/trace.py`
plus the driver-only `RequestResolution` sentinel.  No action, field, or
value is added or renamed.

## Commands

From `reference/tla`:

```
tlc -config Tessera.cfg Tessera.tla
tlc -config TesseraLiveness.cfg Tessera.tla
```

For a trace row, from `reference/tla`:

```
tlc -config ../../tests/tla/configs/<row>.cfg Trace.tla
```

`tests/tla/run_trace_checks.sh` runs the model check, the liveness check, and
every row of `tests/tla/trace_manifest.json` through TLC and checks the
expected exit, token, deadlock cursor, and distinct-state count.

## Statement

The fixed statement the model must satisfy:

(S1) In `reference/tla`, `tlc -config Tessera.cfg Tessera.tla` with
`Cells={c0,c1}`, `Keys={k0}`, `Values={old,new}`, `Txns={T1,T2}`, `Slots=1`,
`Epochs={0,1}`, `ReadTs={1,10}`, `B=2000`, `W=8` checks
`INVARIANTS P1_DecisionAgreement P2_AppliedOnce P3_ReadVisibility
P3_NoValueUnderBarrier P4_NoAbortedVisible P5_Enabled P6_NoStaleMutation
P7_AppliedIdentity` (where `P5_Enabled` is
`\A t \in Txns: (begun[t] /\ requested[t] /\ decision[t]="none") =>
ENABLED Advance(t)`) and reports `Model checking completed. No error has been
found.` with the generated/distinct state counts and TLC runtime recorded in
`reference/tla/RESULTS.md`.

(S2) In `reference/tla`, `tlc -config TesseraLiveness.cfg Tessera.tla` with
`Txns={T1}`, `Cells={c0,c1}`, `Keys={k0}`, `Values={old,new}`, `Slots=1`,
`Epochs={0,1}`, `ReadTs={1,10}`, `B=2000`, `W=8` checks
`SPECIFICATION SpecFaultFree` and `PROPERTIES P2_EventuallyApplied
P5_Progress` and exits 0 with no temporal violation. A1 keeps S1's larger
frozen constants; the liveness instance is the smallest that still exercises
two-cell eventual application and eventual decision, while the T1 legal row's
`TraceP5Bound` covers multi-transaction single-slot contention. The
two-transaction liveness instance is not carried: at the reduced fault-free
constants `Cells={c0}`, `Keys={k0}`, `Values={old,new}`, `Txns={T1,T2}`,
`Slots=1`, `Epochs={0}`, `ReadTs={1}`, `B=2000`, `W=8`, TLC reports four
temporal branches over 26,164 total distinct states, spends 13min17s in the
temporal phase, and continues to 59,532 total distinct states; the frozen
constants `Cells={c0,c1}`, `Epochs={0,1}`, `ReadTs={1,10}` with the same two
transactions OOM at 13.8 GB after 2m06s against a 34,749-state no-fairness
graph. The two-transaction per-action strong-fairness check therefore exceeds
the 10-minute cap, and the one-transaction run is the carried liveness
evidence.

(S3) For each protocol-illegal row in `tests/tla/trace_manifest.json`,
`tlc -config ../../tests/tla/configs/<row>.cfg Trace.tla` exits 11 with
`Deadlock reached`, and `pc` in the final state is the row's mutated event
index. `TraceIllegalT5ReadPast` is the full frozen T5 JSONL as-is (seq1-11:
`read_ok(T,c0,k,new)` at seq10, zombie `read` at seq11); its seq10
`read_ok(T,c0,k,new)` at `read_ts = 1` after the commit applied at `cts = 3`
is rejected by the `ReadVisible` P3 guard at `pc = 10`, not by a stale-epoch
guard. The preceding zombie `read` at epoch 0 is accepted in
`TraceLegalT5Zombie`.

(S4) For each property-illegal row, the full-check cfg exits 10 with the
named `ASSUME` line (`TraceP8`, `TraceP5Bound`, or `TraceP2Complete`); the
runner resolves that line from `Trace.tla` at run time and requires TLC's
`Assumption line <n>` for it. The corresponding `CheckProperties = FALSE`
control cfg exits 0. `illegal_no_vote_commit` is a `TraceP8` row whose
control is `illegal_no_vote_commit_control`.

(S5) The legal rows (`TraceLegalC1`, `TraceLegalC2`, `TraceLegalT1`,
`TraceLegalT3`, `TraceLegalT5Zombie`) exit 0 and report state count
`Len(Trace)+1` (`TraceLegalT3` has 18 events and 19 distinct states); the
malformed row exits 10 with `TraceShape` false.

(S6) In every trace row, `Trace` is the exact frozen public event sequence
(the canonical JSONL; for `TraceLegalT5Zombie`, the derived trace: frozen
events 1-9 plus the frozen seq11 zombie read, renumbered seq1-10, while the
full frozen T5 JSONL is `TraceIllegalT5ReadPast`), and
`<Name>WritesetPairs`, `ValueOf`, and `ReadTsOf` are separate witness maps.
`PrepareStep` and `DecideStep` bind the public `prepare.pts` and `decide.cts`
with the contract guards (`pts > max(MaxAppliedTs(cell), read_ts)`,
`cts > max_c prepared[c][t].pts`, no conflicting decision); trace mode
computes no timestamp. `DecideStep` imposes no vote precondition, because
P8 is a workload-relative property: `TraceP8`'s valid-workload branch
requires `NoNoVote`, all-commit, all-acknowledged-visible, and a `yes` vote
for every prepare of a committed transaction after that prepare and before
its commit decision (`VotesBeforeCommit`). The frozen legal T3 trace carries
that vote; `legal_t1`'s `H` commit remains outside the relation because its
same-cell conflicting writesets make `ValidWorkload` false. The object
accepted or rejected is `Trace`; the local test proves `Trace` equals the
checked-in JSONL (or the derived T5 zombie trace) and the witness maps are
separate and consistent with the checked-in trace metadata.
