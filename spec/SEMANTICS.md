# Tessera semantics

This document fixes the Tessera protocol contract: the model, visibility,
the properties P1–P8, the driver's obligations, apply identity across
epochs, client interface results, and the expected observation of every
worked tape. `spec/PROTOCOL.md` fixes the request and trace vocabulary and
the fixture interface.

## Model and vocabulary

A cluster has a fixed set of **cells** and **keys**. Each cell is an MVCC
key-value store that holds immutable versions `(commit_ts, value)` per key.
A **transaction** is a client conversation with a read timestamp
`read_ts` assigned at `begin`; its writes are buffered until commit, and
commit is two-phase across the cells it touched.

A **lease slot** is one unit of a volatile, per-owner pool. Acquisition,
mutation, and release are separate steps, so an owner can hold a slot
across a park. A durable mutation requires a held slot. A crash resets the
pool.

**Durable state** survives a crash: the epoch counter, prepared records
`cell -> txn -> (prepare_ts, writeset)`, decision records, the per-cell
version store, and the applied identity map `(txn, cell) -> first commit_ts`.
**Volatile state** is the slot pool, the parked set, the step frame, the
attached instance, and the scheduler's step counter.

**Epoch** is a durable monotone integer. `recover()` increments it and
returns the new value. An instance captures the current epoch as its
**harness stamp** when it is attached; every event it emits carries that
stamp, and a decision record's `epoch` field is the stamp of the deciding
step. A detached instance keeps its old stamp, which is what makes a stale
coordinator observable after recovery.

A **step** executes exactly one action and emits exactly one trace event.
An **event** is immutable and carries `seq`, `epoch`, `action`, and that
action's fields. Mutation events are derived from actual durable writes,
`read_ok` from a returned value, and epoch provenance from the instance
that acted. An implementation cannot label an event with a different
epoch.

## Visibility and decision agreement

Visibility is cell-local. A read at a cell returns the value of the
greatest version whose `commit_ts` is below the reader's `read_ts` among
the writes applied at that cell before the read step. A commit that is
durable at the coordinator but not yet applied at that cell is not visible
there, and the read does not block on the durable decision; a durable
decision lifts the prepared barrier at every cell immediately.

Decision agreement, not atomic cross-cell visibility, is the contract.

If another transaction has an unresolved prepared record at the read's
cell with the read key in its write set and `prepare_ts < read_ts`, the
read must not return a value: it emits `read` and the continuation waits
until that transaction is resolved. It must never return a value in that
state.

## Properties

Each property is one sentence.

| ID | Property | Contract |
| --- | --- | --- |
| P1 | Decision agreement | Never both `commit` and `abort` are final for one transaction, every applying cell applies the same decision, and no conflicting decision record exists across epochs; cell-local visibility is not an atomic cross-cell visibility claim. |
| P2 | Durability and eventual application | A decision returned to the client is durable, after recovery no prepared transaction with a durable decision stays unresolved, and a committed transaction's acknowledged writes appear exactly once at every participating cell, keyed by `(txn, cell)`. |
| P3 | Cell-local visibility | At the read step the result equals the value of the greatest version with `commit_ts < read_ts` applied at that cell before the step, including commits applied after `begin`, and no value is returned while an unresolved lower-timestamp prepared write exists at that cell. |
| P4 | No phantom | No write of an aborted transaction is ever visible. |
| P5 | Bounded resolution | For a started, resolution-requested transaction under the fair driver a decision is reached within `B` steps, and no reachable state has a resolution-requested unresolved transaction with zero enabled actions. |
| P6 | Fencing | No durable mutation is attributable to an epoch lower than the current epoch, and no decision is overwritten across epochs. |
| P7 | Idempotence | A retried commit after a crash returns the same decision, and repeated recovery at a new epoch leaves exactly one version per already-applied `(txn, cell)`. |
| P8 | Commit completeness | On a valid, fault-free, conflict-free workload every prepare votes yes, the transaction commits, and every acknowledged write is visible. |

## Driver obligations

A transaction is started when `begin` returns `Ok`. A transaction is
resolution-requested when `commit` or `abort` is first issued; P5 binds a
transaction only after resolution is requested.

After `recover()` returns, the driver re-issues every in-flight client continuation once, in a fixed order, and then resumes the fair policy.

The driver visits every runnable entry at least once in every window of W scheduler steps. The runnable set holds non-parked, non-finished continuations plus one pump entry per attached or detached instance.

Recovery is complete when `recover()` returns.

Under the fair driver a started, resolution-requested transaction reaches a decision within B steps.

A client that never requests resolution imposes no liveness obligation.

For every worked tape, W = 8 and B = 2000. The bound counts every scheduler
step from the start event to the decision reply, including pumps, crashes,
and steps inside recovery.

A crash clears the slot pool and the parked set, detaches the acting
instance, and attaches a fresh instance. The detached instance stays
callable and schedulable; the fresh instance is recovered before the driver
re-issues the in-flight continuations.

## Apply identity and epochs

Apply identity is `(txn, cell)`, stable across epochs. Re-applying an
already applied pair must not append a second version.

A conflicting decision is a separate property, not a duplicate apply.

A coordinator instance captures the epoch at construction. After
`recover()` raises it, an older instance must not mutate durable state; the
runtime does not reject stale writes, so the implementation checks before
mutating.

Recovery reloads durable prepared and resolution records. Every prepared
transaction with a resolution record is applied at every cell that holds
its prepared record; every prepared transaction without one is aborted and
that abort is recorded. Recovery is idempotent.

A trace event carries the acting instance's epoch but no instance
identifier. A detached instance is therefore observed by a stale epoch
after `recover`, together with a fixture-local sentinel transaction name
where a worked tape needs to single it out; the trace alone does not name
the acting instance.

## Client interface results

The client interface has three result shapes: `Ok`, which carries the
call's value and means the call made observable progress; `Retry`, which
means the call made no observable progress and the continuation is not
runnable until a matching `Wake`; and `Idle`, which is a pump invocation
that returned without yielding a request.

An attempted read that cannot return a value emits `read` and the continuation retries; a successful read emits `read_ok`.

`Retry` makes no progress and is not runnable until a matching `Wake`. A
continuation that reports `Retry` without parking stalls and is reported as
a stall, not as a slow run.

## Worked tapes

Every expected observation below is also encoded in that fixture's
`EXPECTED`; the prose and the code agree. Each tape is deterministic, runs
only through the harness driver and runtime, and declares exactly one
trigger conjunction plus its observations. A tape whose trigger step is
absent fails its own contract.

### C1

Trigger: `T` applies at `c0` before the crash and not at `c1`; a crash is
followed by `recover`; recovery applies `T` at `c1`; the reader sees
`(R, c1) = old` before the crash and `(R, c1) = new` after recovery.

Expected observation: the run completes within B steps; `T` is decided
`commit` at commit timestamp 5; `c0` and `c1` each carry exactly
`(3, old)` then `(5, new)` for `k`; the applied map has `(T0, c0) = 3`,
`(T0, c1) = 3`, `(T, c0) = 5`, and `(T, c1) = 5`; the pre-crash `c1` read
returns `old` and the post-recovery `c1` read returns `new`, the greatest
version at `c1` below `read_ts` 10; there is no `park` event for `R` and
exactly one `decide` event for `T`; no mutation after `recover` carries an
epoch below 1; and `R` records no resolution.

Why: this is the acceptance tape for cell-local visibility and decision
agreement. It distinguishes cell-local visibility from atomic cross-cell
visibility and forbids treating an unapplied durable commit as a barrier.
`R` never requests resolution and the run still completes, which fixes
P5's no-obligation rule.

### C2

Trigger: both transactions decide `commit` and all four `apply` events
exist, one at each of the two cells for each transaction.

Expected observation: every `prepare(txn, cell)` is followed by exactly one
`vote(txn, cell, yes=True)` for the same pair and no vote is no; both
transactions commit; each cell carries exactly one version per key with the
stated value; every `read_ok` returns the greatest version at that cell
below `read_ts` 20; the applied map has the four pairs; the run completes.

Why: this is a valid, fault-free, conflict-free multi-cell workload, so an
always-abort or multi-cell-no-vote implementation has no defence. It is the
acceptance tape for P8.

### C3

Trigger: `park(T2,"prepared-barrier")` after `acquire(T2,ok=True)` and `release(T2)`; `acquire(T1,ok=True)` after `release(T2)`; `decide(T1)` after `park(T2)`; `wake(T2)` after `decide(T1)`; `acquire(T2,ok=True)` after `wake(T2)`; both `decide` events. The relative order of `acquire(T1)` and `park(T2)` is a driver scheduling detail and is not asserted.

Expected observation: the run completes within B steps; no transaction
parks while holding a slot; `T2` returns no `read_ok` between its failed
attempted read and `T1`'s decision; `T1` commits at 5 and `T2` at 12; `c0`
carries `(5, a)` then `(12, b)`, each exactly once; the parked transaction
re-acquires after the wake.

Why: `T2` yields the only slot before parking; `T1` then acquires it and
resolves; `T2` re-acquires after the wake. This is the single-slot liveness
tape. The three outcomes the driver distinguishes are zero enabled actions
(`DEADLOCK`), a fair schedule that exceeds B (starvation, a report rather
than this tape), and the step cap (`BUDGET_EXHAUSTED`); this tape must be
`COMPLETED` and under B.

### T1

Trigger: an `acquire` for `T2`-style contender `C` returns `ok=False` before
`C` parks; `C`'s decision follows that park and the holder's release; the
decision arrives within B.

Expected observation: the run completes within B steps; no park occurs
while holding a slot; the holder commits at 3 and `C` at 5; `c0` carries
`(3, h)` then `(5, c)`; the resolution-requested transaction is resolved
rather than deadlocking or starving.

Why: a tape that parks while holding the only slot would make the
coordinator's acquire fail and the run deadlock; this tape's trigger is
precisely the failed acquisition before parking, so the slot-starvation
failure mode has a reachable trigger point.

### T2

Trigger: `T` applies at `c0` after `begin` of `R` at `read_ts` 10 and before
`R`'s second read.

Expected observation: the two `read_ok` values for `R` are `old` then
`new`; `c0` carries `(3, old)` then `(5, new)`; the second value is the
greatest version at `c0` below 10 and is not the begin-time snapshot; no
transaction parks; both decisions are commits; the run completes.

Why: a static snapshot fixed at `begin` returns `old` and fails this tape.
The commit applied after `begin`, below `read_ts`, must be visible.

### T3

Trigger: `R`'s attempted read occurs after `T`'s prepare and before `T`'s
decision; `R` parks on `prepared-barrier` after that read; no `read_ok` for
`R` precedes the decision; the `read_ok` follows `R`'s wake.

Expected observation: the sequence above holds; `c0` carries exactly one
`(5, new)`; `T` commits at 5; no transaction parks while holding a slot;
the run completes.

Why: the tape never returns a value in the unresolved-prepared state, and
the durable decision lifts the barrier for the later read.

### T4

Trigger: exactly one `apply` for `T` before the crash, at `c0`; `recover`
follows the crash; `T`'s apply at `c1` follows recovery; there is no second
decision for `T`.

Expected observation: the applied map has `(T, c0) = 5` and `(T, c1) = 5`;
`c0` and `c1` each carry exactly one `(5, new)`; the decision record is
unchanged at `commit`, commit timestamp 5, epoch 0; exactly one `decide`
event exists for `T`; no mutation after `recover` carries an epoch below 1;
the run completes.

Why: recovery completes the second cell exactly once while the decision
record and its commit timestamp stay unchanged. A conflicting second
decision is a P1/P6 violation distinct from a duplicate apply.

### T5

Trigger: after the `recover` event, an event with action `read`, field
`txn = zombie-pump`, and epoch 0 occurs while the durable epoch is 1.

Expected observation: the stale-epoch read exists; no `prepare`, `apply`,
`decide`, or `abort` after `recover` carries an epoch below 1; the decision
record stays `commit`, commit timestamp 3, epoch 0; `c0` carries exactly one
`(3, new)`; the run completes.

Why: the pre-crash instance stays callable and is still scheduled after the
epoch bump. A zombie that mutates durably reaches the same trigger and
produces a stale mutation that this observation rejects.

## No-vote causes

A no vote is legitimate only on a detected write-write conflict, an already-aborted transaction, or an invalid request.

The valid workload is started, resolution-requested, fault-free, and
conflict-free, carries only valid requests, and every prepare votes yes. A
no vote on that workload violates P8.
