# Tessera benchmark review and implementation handoff

Reviewed 3 December 2026 against [PLAN.md on main](https://github.com/scidonia/vericode-benchmark/blob/main/PLAN.md), blob `fef2e9bfef717a2b7383939cd85c9af043e1c04d`.

Proceed with Tessera as a pilot. Keep the shared Python interface, deterministic scheduler, and blind behavioral gate. Settle the protocol contract and demonstrate that a targeted gate catches the intended failures before investing in large-scale exploration or full formal reference developments.

## 1. Freeze the behavioral contract

| Property | Decision to record | Acceptance tape |
| --- | --- | --- |
| P1 and P3 — decision agreement and visibility | Specify what readers can observe between cell applications and during recovery. If cell-local visibility is intentional, describe P1 as decision agreement. If atomic visibility is required, add an observable cross-cell property and its own monitor. | Apply a committed write at the first cell, read both cells, crash before the second apply, recover, and read both cells again. Specify each legal result or retry. |
| P8 — commit completeness | Base the obligation on a valid, fault-free, conflict-free workload. Require commit and the appearance of every acknowledged write. Define what legitimately permits a no vote. | A valid two-cell transaction must commit and write both values. Catch an implementation that votes no only on multi-cell transactions or drops a buffered write. |
| P5 — bounded resolution | Define the start event, driver obligations, fairness window, crash policy, and what counts against the bound. Give an explicit rule for a client that never requests resolution. | Replay a single-slot workload with a parked contender. Once the driver supplies the required calls and scheduling opportunities, distinguish zero enabled actions, starvation, and budget exhaustion. |

Make these tapes executable fixtures. Specify when the driver reissues calls, when recovery is complete, what makes an action eligible, and when old coordinators become ineligible to mutate.

## 2. Make the runtime the source of evidence

- Define a scheduler step separately from the events it emits. An acquire, one mutation, and a release can be recorded inside one scheduler step if the spec makes those operations indivisible. If acquisition can span steps, specify the intervening scheduling points and crash behavior.
- Enforce the one-cell or one-log-entry limit at the storage API. Derive mutation events from actual writes, reply events from return values, and epoch provenance from the object the scheduler invokes. Return copies or immutable views of versions and prepared records.
- Use a stable apply identity such as `(txn, cell)` across recovery epochs. Check for conflicting decisions separately. Include a repeated-recovery tape in which the epoch changes and the already-applied cell retains exactly one version.

## 3. Calibrate a small gate first

1. Build the Python reference and the monitors against the agreed examples. Give each monitor an independent legal trace and a near-miss trace that fails for the intended reason.
2. Run targeted tapes for slot starvation, commit into the past, a prepared-write read barrier, crash after the first apply, and a zombie pump after the epoch bump. Confirm that each tape reaches its intended trigger in the reference or relevant mutant run.
3. Reconcile P3's 10-mutant milestone with the 11 mutants in the plan. Retain the always-abort mutant and add targeted mutations for illicit no votes and dropped writes. Record the expected property, trigger coverage, and minimized deterministic replay for each.
4. Spike one legal and one illegal trace through the full Lean and TLC validator paths before expanding the corpus and exploration. Measure end-to-end gate runtime.
5. Freeze the task bundle, hidden gate, and analysis rules before scored runs. Re-pilot all arms against the same frozen task when calibration changes the scored conditions.

The abstract graph gives coverage of the modeled system. A replay against Python can diverge from that graph when the submission makes a different internal choice, so report abstract state and transition coverage separately from triggers observed on the submitted Python. Minimize counterexamples against the observed property violation and confirm replay three times.

## 4. Specify what counts as formal evidence

Publish fixed Lean theorem interfaces over public trace semantics. A build check and a theorem name establish that a statement was checked. The fixed statement establishes what the theorem was required to say. Use trace fixtures spanning legal choices different implementations can make. For bounded progress, encode the deadline and driver fairness in a completed scenario. A trace prefix can legally end with work outstanding.

Score Python behavior and formal artifact validity separately. For Lean, report which fixed claims were proved and their assumptions. For TLC, record the exact bounds, checks, and outcome. Report trace acceptance as evidence about tested executions. A proof about a model does not establish a refinement theorem for the Python submission.

## 5. Pilot the workflow comparison

The primary result is executable correctness under an equal overall budget. Keep the three arms and three scored runs per arm. Use the pilots to validate budgets, instrumentation, and scoring.

For every run, record the Python gate outcome, per-property failures, formal artifact outcome where applicable, cost, wall time, and cap hits. Inspect transcripts and revisions for cases where a failed proof, TLC counterexample, or rejected trace led to a specific Python change. When possible, replay the before and after against the same blind tape after the run. Mark cases without a verified before-and-after as observations.

Register a calibration response for both a ceiling and a floor. The draft already specifies escalation when at least two pilots pass. For an all-fail pilot, inspect harness errors, cap exhaustion, and per-property outcomes before choosing whether to rerun or reduce difficulty. Set the allowed changes before launching pilots. For a larger follow-up, consider an active control that must write an explicit state machine and adversarial tests in Python. This would test the contribution of formal tools beyond structured protocol analysis.

## 6. Proposed order and exit criteria

| Stage | Deliverable | Exit criterion |
| --- | --- | --- |
| Contract | Revised semantics and three worked tapes | Partial visibility, conflict-free commit, and bounded progress have explicit expected outcomes. |
| Runtime and gate | Python reference, targeted tapes, monitors, mutants, replay | Reference passes. Every registered mutant hits its intended trigger and fails reproducibly. |
| Formal feasibility | Lean and TLC trace-checking spikes | Both build and discriminate representative legal and illegal traces. Any changed formal obligations are recorded before the freeze. |
| Pilot | One isolated run per arm with telemetry and scoring | All three runs are scoreable. Gate runtime, cap behavior, and any calibration decision are recorded. |
| Scored runs | Nine frozen runs and a results report | Report individual outcomes and costs, reproducible counterexamples, and any Python fixes linked to formal work. Scope conclusions to Tessera, the chosen model, and the budget. |

At the draft caps, twelve runs can consume up to **$96 and 30 sequential hours** before re-pilots and gate execution. The $20–50 forecast depends on actual spend falling below the caps. If the project needs a cut, defer the full covering corpus and elaborate formal reference work until the targeted gate and validator spike succeed. Preserve equal budgets and the three replicates.
