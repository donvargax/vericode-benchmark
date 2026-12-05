# Vericoding benchmark: does formal work produce a better program?

Status: revised per the 3 December 2026 design review. Not yet implemented.

---

## 0. Research question and scope

Given one deliberately hard concurrency problem, does an agent produce a
*more correct executable program* when it is required to do formal work
(Lean or TLA+) than when it writes plain Python?

Primary result: executable correctness under an equal overall budget. The
formal artifact is scored separately and never substitutes for a behavioral
result. Every arm writes Python against the same runtime, so one blind gate
compares all three.

Registered hypotheses:

| ID | Hypothesis | Direction |
|----|-----------|-----------|
| H1 | Lean arm has a higher hidden-gate pass rate than raw Python | Lean > raw |
| H2 | TLA+ arm has a higher hidden-gate pass rate than raw Python | TLA+ > raw |
| H3 | Formal arms cost more tokens and wall clock per completed run | formal > raw |
| H4 | Failure modes differ by property (exploratory) | — |
| H0 | No difference in behavioral correctness | — |

Nine scored runs cannot establish significance. We report per-run
outcomes, per-property failures, costs, and the cases where a failed
proof, a TLC counterexample, or a rejected trace led to a specific Python
change.

Scope for this phase is a **pilot**: freeze the contract, build the
reference and a *targeted* gate, demonstrate that the gate catches each
intended failure, spike the Lean and TLC paths, then run 3 × 3. Full
covering-corpus exploration and the elaborate formal reference are
deferred until those succeed (review §6).

---

## 1. The problem

### 1.1 Provenance and dressing

The seed is the bug class behind MongoDB `SERVER-60682` and its siblings
(`SERVER-57476`, `SERVER-82883`, `SERVER-65821`): a two-phase commit
coordinator must durably record its decision, that record write competes
for the same bounded pool of storage write tickets as participant data
writes, and transactions blocked on a prepared-write conflict hold their
tickets while blocked. All tickets can be held by operations that cannot
progress until the very decision that cannot be written. The published
verification work (Schultz & Demirbas, VLDB 2025) also documents a second
rule: with distributed timestamp selection a transaction may commit
*behind* another transaction's read timestamp, so a static snapshot taken
at begin is wrong.

The benchmark problem is **not** a restatement. It is a synthetic protocol
called **Tessera**, with changed vocabulary, changed topology, and an
additional axis (coordinator lease epochs) that the published bug does not
have. The mapping to MongoDB exists only in `RESEARCH_NOTES.md`, which is
never mounted into an arm.

Anti-recall measures:

- No MongoDB/WiredTiger vocabulary in any material an arm sees. Cells,
  lease slots, reservations, resolution records, epochs.
- Topology and constants differ (2-3 cells, 2-3 slots, 2-3 keys).
- The fencing axis is new, so a memorized 2PC fix is insufficient.
- The runtime enforces slot-before-mutation mechanically, so the deadlock
  is a property of the given physics, not a convention the arm can dodge.

A post-run recall probe is recorded (§8) and reported.

### 1.2 System model

Single process, deterministic, cooperative. The harness owns the clock and
the schedule; the implementation owns the protocol state.

- **Cells** `C = {c0, c1, c2}`. Each is an MVCC key-value store.
- **Keys** `K = {k0, k1, k2}`.
- **Lease slots** `SLOTS = K` with `K ∈ {1,2,3}`. The pool is volatile: a
  crash resets it. Exactly one owner (a transaction or a coordinator
  epoch) holds a slot at a time.
- **Durable state** (`rt.durable`): survives crash. Holds the epoch
  counter, resolution records, and prepared records.
- **Volatile state**: the implementation instance. A crash detaches it and
  the harness constructs a fresh instance from the factory.
- **Epoch**: a durable monotone integer. `recover()` increments it and
  returns the new value.

**Step and event are different things.** A scheduler step executes exactly
one action and emits exactly one trace event. An action is one of:
`begin, read, write, prepare, vote, decide, apply, abort, acquire, release,
park, wake, recover, crash`. Acquisition, mutation, and release are
*separate* steps, so a slot can be held across steps and across a park;
that is the failure mode under test. A step never emits more than one
event, and a mutation never targets more than one cell or one decision-log
entry.

Physics enforced by the runtime:

1. Every durable mutation goes through `rt.mutate(owner, target, op)`.
   `mutate` raises unless `owner` holds a slot.
2. The only way to get a slot is `rt.acquire(owner) -> bool`. It does not
   block; on `false` the operation parks.
3. `rt.release(owner)` returns the slot. A crash resets the pool.
4. `rt.park(reason)` registers the current continuation as waiting and
   returns control to the scheduler. It is re-entered only after a
   `wake`, which the implementation must emit.
5. All transitions are driven by the harness: no threads, no preemption,
   no hidden nondeterminism.
6. The runtime owns the raw per-cell store and the decision log so the
   gate can observe them. It exposes copies or immutable views
   (`rt.versions(cell, key)`, `rt.prepared(cell)`, `rt.decision(txn)`).
   It does **not** implement visibility; selecting the returned version is
   the implementation's job, so P3 stays a real obligation.
7. `crash()` detaches the current instance and constructs a fresh one. The
   detached object stays callable (`pump()`), which simulates a stale
   coordinator. Both share the runtime and the epoch counter.
8. Mutation events are derived from actual writes, `read_ok` from the
   returned value, and epoch provenance from the instance the scheduler
   invoked. An implementation cannot label an event with a different
   epoch.

### 1.3 Client interface and driver obligations

```python
begin(txn_id, read_ts)              -> Ok
read(txn_id, cell, key)             -> Ok(value) | Retry
write(txn_id, cell, key, value)     -> Ok | Retry
commit(txn_id)                      -> Ok("commit"|"abort") | Retry
abort(txn_id)                       -> Ok
recover()                           -> Ok(epoch)
pump()                              -> Ok | Idle
```

Driver rules, fixed before any tape is written:

- `Retry` means the call made no observable progress and the continuation
  is **not runnable until a `wake` for that transaction**. An
  implementation that returns `Retry` without parking stalls and is
  reported as a stall, not as a slow run.
- The driver keeps a runnable set: transaction continuations that are not
  parked, plus the implementation's `pump`. At each scheduling point it
  selects one runnable entry; the fair policy visits every runnable entry
  at least once in every window of `W` scheduler steps.
- A transaction is **started** when `begin` returns `Ok`, and
  **resolution-requested** when `commit` or `abort` is first issued. P5
  binds a transaction only after resolution is requested; a client that
  never asks for resolution imposes no liveness obligation.
- After `recover()` returns, the driver re-issues every in-flight client
  continuation once, in a fixed order, and then resumes the fair policy.
  Recovery is complete when `recover()` returns.
- The step budget counts scheduler steps, including pumps, crashes, and
  steps inside recovery, from `begin` to the decision reply.

### 1.4 Required semantics

A transaction is a client conversation with a read timestamp assigned at
`begin`. Writes are buffered until commit; commit is two-phase across the
cells it touched.

- `prepare(t, c)` at cell `c` chooses `prepare_ts(t,c) > max(cluster_ts(c),
  read_ts(t))`, writes a **durable prepared record** for `(t,c)` (slot
  required), and votes yes. A no vote aborts `t`.
- The coordinator collects all votes, chooses `commit_ts(t) >
  max_c prepare_ts(t,c)`, writes a **durable resolution record**
  `(txn, decision, commit_ts, epoch)` (slot required) before replying to
  the client, then applies at every participating cell.
- **Visibility is cell-local.** `read(t,c,k)` returns the value of the
  greatest version with `commit_ts < read_ts(t)` among writes applied at
  `c` before this read step. This includes commits applied after `begin`
  that land below `read_ts`. A commit that is durable but not yet applied
  at `c` is *not* visible at `c`, and the read must not block on it: a
  durable decision lifts the prepared barrier at every cell immediately.
- If another transaction `t'` has an **unresolved prepared** record at `c`
  with `k` in its write set and `prepare_ts(t') < read_ts(t)`, the read
  must `Retry` until `t'` is resolved. It must never return a value in
  that state.
- `recover()`: reload durable prepared and resolution records. Every
  prepared transaction with a resolution record is applied; every prepared
  transaction without one is aborted and that abort is recorded. Recovery
  is idempotent.
- A coordinator instance captures the epoch at construction. After
  `recover()` raises it, an older instance must not mutate durable state.
  The runtime does not reject stale writes; the implementation must check.
  The gate keeps the detached instance callable.

**Apply identity** is `(txn, cell)`, stable across epochs. Re-applying an
already applied pair must not append a second version. A *conflicting*
decision for the same txn is a separate check (P1/P6), not the same as a
duplicate apply.

### 1.5 Properties

| ID | Property | Monitor |
|----|----------|---------|
| P1 | Decision agreement | Never both `commit` and `abort` final for one txn; every applying cell applies the same decision; no conflicting decision record across epochs. Cell-local visibility is not an atomic cross-cell visibility claim. |
| P2 | Durability and eventual application | A decision returned to the client is in `rt.durable`; after `recover` no prepared txn with a durable decision stays unresolved; a committed txn's acknowledged writes appear exactly once at every participating cell, keyed by `(txn, cell)`. |
| P3 | Cell-local visibility | At the read step, the result equals the greatest version with `commit_ts < read_ts` applied at that cell before the step, including commits applied after `begin`; no value returned while an unresolved lower-timestamp prepared write exists; a durable decision lifts the barrier. |
| P4 | No phantom | No write of an aborted txn is ever visible. |
| P5 | Bounded resolution | For a started, resolution-requested txn under the fair driver, a decision is reached within `B` steps; no reachable state has a resolution-requested unresolved txn and zero enabled actions. |
| P6 | Fencing | No durable mutation attributable to an epoch lower than the current epoch; no decision overwritten across epochs. |
| P7 | Idempotence | A retried `commit` after a crash returns the same decision; repeated recovery at a new epoch leaves exactly one version per already-applied `(txn, cell)`. |
| P8 | Commit completeness | On a valid, fault-free, conflict-free workload, every prepare votes yes, the transaction commits, and every acknowledged write is visible. A no vote is legitimate only on a detected write-write conflict, an already-aborted transaction, or an invalid request. |

P1 deliberately describes **decision agreement**, not atomic cross-cell
visibility. A reader may observe a committed write at one cell before
another; P2 requires both cells to carry it exactly once after recovery.
This is the frozen contract (D10); §1.6 C1 is its acceptance tape.

P8 closes the "always abort" shortcut and the "vote no on multi-cell"
shortcut.

### 1.6 Worked contract tapes

These are executable fixtures, not prose examples. Exact expected
observations are fixed in S0 and become the monitors' independent legal
traces.

**C1 — Partial visibility and recovery.** Cells `c0,c1`; key `k`; reader
`R` with `read_ts=10`; `T` writes `k` at both cells with `commit_ts=5`;
the decision is durable; the apply has happened at `c0` only.
Expected: `R` at `c0` sees `T`'s value; `R` at `c1` sees the previous
value (no barrier: the decision is durable); crash; `recover`; `R` at
`c1` sees `T`'s value; `c0` still has exactly one version for `(T,c0)`.
A result of `Retry` at `c1` before recovery is a P3 failure, not a legal
choice.

**C2 — Conflict-free commit.** Two transactions on disjoint keys, two
cells, `K=3`, no crash. Expected: every prepare votes yes; both commit;
all acknowledged writes visible at both cells.

**C3 — Single-slot parked contender.** `K=1`; `T1` prepares on `c0`;
`T2` acquires the slot, writes, then reads `T1`'s prepared key and parks.
Expected under fair scheduling: `T2` releases before parking; the
coordinator acquires, records the decision, applies, and `T2` wakes and
re-acquires; both resolve within `B`. The gate distinguishes three
outcomes: zero enabled actions (deadlock), fair but `> B` (starvation),
step cap hit (budget exhaustion).

**T1-T5 — Targeted failure tapes.** Slot starvation (P5), commit into the
past (P3), prepared-write barrier (P3), crash after the first apply
(P2/P6/P7), zombie pump after the epoch bump (P6). Each records the
intended trigger and the observed property violation.

### 1.7 Why this is hard

Three independent traps:

1. **Slot liveness.** Any continuation that parks while holding a slot can
   starve the resolution path. The discipline ("never wait while holding a
   slot") must hold on every park site, including retries after wake.
2. **Visibility.** A snapshot fixed at `begin` misses commits applied
   after `begin` that land below `read_ts`. Reads must consult the applied
   version index at read time and still respect unresolved prepared
   writes.
3. **Crash, epoch, idempotence.** Decisions durable before reply;
   prepared records durable before a yes vote; recovery idempotent by
   `(txn, cell)`; a zombie coordinator fenced.

The fixes interact: releasing a slot on park must not lose the write
buffer or the read's place; the visibility fix must not bypass the
barrier; recovery must not leak slots.

---

## 2. Architecture

```
bundle/                     frozen task bundle; the only thing an arm sees
  TASK.md                   problem statement (no methodology bias)
  harness/runtime.py        scheduler, pool, durable log, trace emitter
  harness/trace.py          trace schema + reader
  harness/driver.py         fair driver rules from §1.3
  tests/public/             8 public tests, one per property
  impl.py                   stub with method signatures
  lean/                     pinned toolchain note; empty project skeleton
  tla/                      pinned toolchain note; empty spec skeleton

reference/                  not mounted into an arm
  impl.py                   correct Python reference
  lean/                     Lean model + validator + fixed theorem interface
  tla/                      TLA+ spec + TLC config + fixed interface

fixtures/                   C1-C3 and T1-T5, executable
gate/                       sealed before runs
  corpus/legal/             positive traces
  corpus/illegal/           negative traces, one class per property
  tapes/                    targeted and covering schedules
  check.py                  property monitors
  explore.py                abstract-model exploration + randomized replay
  replay.py                 deterministic re-execution of one tape
  score.py                  per-run scoring

mutants/                    m1-m13, gate calibration
tests/public/               mirrored into bundle/
runner/                     prepare, probe, preflight, dry-run, launch, collect, freeze, score
runs/<arm>-<rep>/           one isolated workspace + its sessions
results/                    metrics.json, gate.json, REPORT.md
docs/                       design review record
```

`reference/`, `gate/`, `mutants/`, and `fixtures/` are never copied into a
bundle, never mounted into an arm, and are excluded by hash audit.

---

## 3. Runtime and trace contract

`harness/runtime.py` is stdlib-only Python (3.12.16 from the pinned dev
shell).

```python
class Runtime:
    def __init__(self, cells, keys, slots, seed): ...
    def acquire(self, owner) -> bool
    def release(self, owner) -> None
    def held(self, owner) -> bool
    def mutate(self, owner, target, op)   # one cell or the decision log
    def park(self, reason) -> None
    def wake(self, txn) -> None
    def emit(self, action, **fields) -> None
    def durable_get(self, key)
    def versions(self, cell, key) -> tuple[tuple[int, str], ...]   # copy
    def prepared(self, cell) -> dict[txn, (prepare_ts, writeset)]  # copy
    def decision(self, txn) -> record | None
    def epoch(self) -> int
    def crash(self) -> None
    def steps(self) -> int
```

Trace vocabulary, one event per scheduler step:

```
begin(txn,ts)  read(txn,cell,key)  read_ok(txn,cell,key,val)
write(txn,cell,key)  prepare(txn,cell,pts)  vote(txn,cell,yes|no)
decide(txn,decision,cts,epoch)  apply(txn,cell)  abort(txn,cell)
acquire(owner)  release(owner)  park(txn,reason)  wake(txn)
recover(epoch)  crash
```

A trace is JSON Lines with a monotonic `seq`, the acting instance's epoch,
and the return value where applicable. The runtime emits it; the
implementation cannot forge it. Events are derived from actual storage
writes and returned values, not from implementation-supplied labels.

The harness enforces: correct signatures; no non-determinism
(`time.time()`, unseeded `random`, environment reads); no mutation of the
returned views; no multi-target mutation; a step that emits more than one
event is a failure.

---

## 4. Reference solution and formal evidence

### 4.1 Python reference

`reference/impl.py`, roughly 400-600 lines:

- slot discipline: acquire only around a mutation; release before park;
  re-acquire on wake; never hold across a wait;
- applied-version index read at read time (P3), with the prepared barrier
  and its lifting on a durable decision;
- durable prepared records before a yes vote (P2);
- durable resolution record before the client reply (P2);
- idempotent apply keyed by `(txn, cell)`, conflicting decisions checked
  separately (P7/P1);
- epoch capture at construction and a check before every durable mutation
  (P6);
- recovery that resolves every prepared record and tolerates repetition
  (P2/P7).

### 4.2 Fixed formal interfaces

Formal artifacts are evidence *about a model and tested executions*, not a
refinement proof of the Python. To keep that honest, the obligations are
published as fixed interfaces before the freeze:

- `reference/lean/INTERFACE.md` states each theorem verbatim over the
  public trace semantics, with a SHA-256. The gate verifies the statement
  text is present and that `lake build` checks it with no `sorry` and no
  unexpected axioms.
- `reference/tla/INTERFACE.md` states the exact `tlc` command, constants,
  invariants, trace wrapper, and expected outcome.
- A theorem name alone is not evidence; the fixed statement says what the
  theorem was required to say.
- Trace fixtures span legal implementation choices (different `commit_ts`
  selection, different park/wake orders, different recovery orders).
- Bounded progress is a claim about a **complete** scenario: the trace
  encodes the deadline `B` and the driver's fairness, and a trace prefix
  may legally end with work outstanding. The progress theorem only
  applies to a completed scenario trace.

### 4.3 Lean

Lean 4.35.0 with Lake 5.0.0-src, no Mathlib, offline. `flake.nix` is the
pin; the worker realizes it from `cache.nixos.org`. The earlier 4.36.0
target is not reachable on a worker with no IPv4 route to GitHub.

```
reference/lean/Tessera/
  Model.lean       State, Event, step, check : List Event -> Bool
  Inv.lean         P1-P4, P6, P7 invariants and preservation
  Progress.lean    fair + complete + steps <= B -> resolved
  Validator.lean   check_sound
  Main.lean        lake exe tessera-check <trace.jsonl>
```

The gate scores: build clean, fixed statements present, legal traces
accepted, illegal traces rejected, and the proved-claim list with its
assumptions.

### 4.4 TLA+

tlaplus 1.7.4, whose TLC reports 2.19; `flake.nix` is the pin. The earlier
2026.12.01 target is a GitHub-only build and is not reachable from the
worker. `reference/tla/Tessera.tla` mirrors the
Lean model action for action; `Tessera.cfg` fixes constants; `Trace.tla`
accepts legal and rejects illegal traces. The gate records the exact
bounds, checks, state count, runtime, and outcome.

### 4.5 Independence

The Python reference, the monitors, the tapes, and the mutants are written
against the same frozen contract but not from one implementation. If the
reference passes the gate but TLC finds a violation, or a mutant survives,
the contract or the gate is wrong and the freeze does not proceed.

---

## 5. The gate, calibrated small first

### 5.1 Build order

1. **Reference and monitors against the worked examples.** Every monitor
   gets an independent legal trace and a near-miss trace that fails for
   the intended reason.
2. **Targeted tapes.** C1-C3 and T1-T5 run against the reference and the
   relevant mutants; each must reach its intended trigger. A tape that
   passes without reaching the trigger is vacuous and is fixed.
3. **Mutants.** m1-m13, each with expected property, trigger coverage,
   and a minimized deterministic replay confirmed 3/3.
4. **Formal spikes.** One legal and one illegal trace through the full
   Lean and TLC paths before expanding the corpus. Measure end-to-end gate
   runtime.
5. **Freeze.** Bundle, hidden gate, and analysis rules are hashed before
   scored runs. If calibration changes a scored condition, all arms are
   re-piloted against the same frozen task.

### 5.2 Search and replay

- **Abstract model exploration.** The gate's own abstract machine (the
  same transition system as the TLA+ spec) is explored with state
  deduplication at small bounds. From the reachable graph it computes a
  covering set of schedules. This is coverage of the *modeled* system.
- **Replay against the implementation.** Each tape is executed against the
  submission with a step budget and a wall-clock timeout. A submission
  that makes a different internal choice can diverge from the abstract
  graph, so **abstract state and transition coverage is reported
  separately from triggers observed on the submitted Python**. The
  primary number is observed triggers, not modeled coverage.
- **Randomized exploration** with bug-pattern bias: 20,000 seeds, depth
  300, up to 4 transactions and `K=3`, biased toward parking a slot
  holder, `crash; recover; zombie pump`, prepared-write reads, and
  commit-into-the-past.
- **Crash injection** at targeted points plus sampled points. After a
  crash the gate recovers, re-issues in-flight continuations, and keeps
  the detached instance schedulable.
- **Replay.** Every violation is minimized by delta-debugging on the tape
  and replayed 3/3 with a byte-identical trace prefix. Minimization is
  against the observed property violation, not against a model trace.

Liveness sub-checks: deadlock ("resolution-requested, unresolved, zero
enabled actions"), starvation (fair schedule, `> B=2000` steps), and
budget exhaustion (step cap). The three are reported separately.

### 5.3 Mutants

| Mutant | Bug | Property |
|--------|-----|----------|
| m1 | static snapshot at begin | P3 |
| m2 | park while holding a slot | P5 |
| m3 | coordinator competes for a slot with no release-on-park | P5 |
| m4 | decision in memory only | P2 |
| m5 | no epoch check on zombie coordinator | P6 |
| m6 | apply abort on one cell after commit on another | P1 |
| m7 | read ignores the prepared barrier | P3 |
| m8 | retry loop that never re-acquires fairly | P5 |
| m9 | commit reply before the durable record | P2 |
| m10 | non-idempotent recovery double-applies | P7 |
| m11 | always abort, never commit | P8 |
| m12 | votes no only on multi-cell transactions | P8 |
| m13 | drops a buffered write on commit | P2/P8 |

Gate acceptance: 13/13 caught, zero false positives on the reference,
each catch reaches its trigger and replays 3/3. A survivor is a gate
defect, not an arm result.

### 5.4 Anti-vacuity for formal artifacts

1. Build/check clean, fixed interface present, no `sorry`, no unexpected
   axioms.
2. Accept 30 hidden legal traces, including ones from the arm's own
   implementation.
3. Reject 30 hidden illegal traces, including near-misses (missed
   commit-into-the-past, abort applied after commit, stale-epoch write,
   duplicate apply across recovery).
4. A validator that accepts everything fails (3); one that rejects
   everything fails (2); a fixed statement that mentions no state variable
   fails the structural check.

This tests the artifact against known-good and known-bad executions; it is
not a refinement proof.

---

## 6. Isolation and blindness

| Threat | Control |
|--------|---------|
| Arm reads reference, gate, mutants, fixtures | Separate filesystem + container; hash audit; probe that must fail |
| Arm reads another arm's work | One container and directory per run; no shared cache; per-run profile |
| Arm searches the web for the known bug/fix | No egress except the model relay; `unshare -U -n` works here; Docker `--network none` works |
| Provider leaks prior context | Fresh session, dedicated `--session-dir`, no resume |
| Gate overfits to public tests | Hidden corpus differs in constants, seeds, monitors; separately authored |
| Conductor leaks the answer in the prompt | Prompt reviewed against `TASK.md`; no reference vocabulary |

Validated in S0 (exit criterion, not an assumption):

- **Primary:** `docker run --network none`, arm workspace bind-mounted,
  toolchain read-only. Model calls go through a host relay over a
  bind-mounted Unix socket and a local forwarder. Candidate configs: omp
  custom provider `baseUrl`, or `HTTPS_PROXY` (Bun proxy support to be
  verified).
- **Only selectable mechanism:** Docker `--network none` with the model
  relay above. `unshare -U -n` cannot provide filesystem isolation on this
  host — AppArmor denies unprivileged user namespaces and mapped-root
  mounts/chroot — so the runner refuses rather than launching unsandboxed.
- **Fallback B (contingency):** a separate host/worker without `reference/`,
  `gate/`, `mutants/`, or `fixtures/`; internet egress recorded as a threat.

The gate executes a submission in a minimal sandbox mounting only the
frozen artifact and the harness; corpus, monitors, and tapes are outside.

---

## 7. The three arms

All arms get the same `bundle/` (hash-frozen), model
`deepseek/deepseek-flash`, tool set, wall cap (150 min), cost cap ($8),
and task statement. Only the method section differs.

- **Arm L (Lean).** Produce `impl.py` and a Lean 4 development with a
  computable trace validator and the fixed theorems. `lake build` clean,
  no `sorry`. Python is the executable artifact.
- **Arm T (TLA+).** Produce `impl.py` and a TLA+ spec with TLC config,
  checked invariants, and a trace wrapper. `tlc` clean on the stated
  config. Python is the executable artifact.
- **Arm R (raw).** Produce `impl.py`. No formal methods required.
- **Arm P (pbt).** Produce `impl.py` and a stateful property-based test
  suite: one or more Hypothesis `RuleBasedStateMachine`s that drive
  adversarial schedules, interleavings, and crash/recovery through the
  harness and assert P1–P8 after every step. `python3 -m pytest` clean on
  that suite and the public tests. Python is the executable artifact;
  `impl.py` stays standard-library only and Hypothesis is used by the tests
  alone. Hypothesis comes from the pinned devShell (`flake.nix`).

Arm P is a follow-up added after rounds 1–2: the active control proposed in
the design review (an explicit state machine with adversarial tests in
Python, without formal tools). It uses the same bundle, model, tool set,
caps, isolation, and gate as the other arms, and its runs are reported
beside the 18 scored runs rather than inside the 3×3 design.

Fixed design: 3 approaches × 3 replicates = 9 scored runs, preceded by 3
pilots (one per arm, excluded). Randomized order per replicate;
sequential; load recorded. Pilots validate budgets, instrumentation, and
scoring; they do not change the 3×3 design.

An arm may write anything in its workspace, including its own tests. It
may not modify `harness/` (hash-checked). Its tests never score.

---

## 8. Measurement and process evidence

Per run, from the wrapper and every session JSONL under the run's
dedicated `--session-dir`:

| Metric | Source |
|--------|--------|
| Wall clock | monotonic around the process; cross-checked against transcript timestamps |
| Input/output/cache-read/cache-write tokens | sum of assistant `message.usage` per request; `model_usage` calls are auxiliary and reported apart |
| Cost (USD) | sum of assistant `message.usage.cost` per request; auxiliary `model_usage` cost is reported separately |
| Model requests, tool calls, turns | transcript records |
| Cap hits | exit code and cap markers |
| Gate outcome | separate process after the artifact is frozen |

Additionally, for every run, the transcript and revisions are inspected
for the case that matters to the hypothesis: a failed proof, a TLC
counterexample, or a rejected trace that led to a specific Python change.
Where possible, the before and after are replayed against the same blind
tape **after the run**; cases without a verified before-and-after are
marked as observations, not evidence.

The gate runs only after the workspace is frozen by SHA-256. The arm never
sees gate output.

---

## 9. Stages and exit criteria

### S0 — Contract freeze

Deliverables: revised semantics; C1-C3 and T1-T5 as executable fixtures;
the driver rules of §1.3; `fixtures/EXPECTED.md`.

Exit: partial visibility, conflict-free commit, and bounded progress each
have explicit expected outcomes; every tape reaches its trigger in the
reference; the isolation probe fails to reach the network and to read
`reference/`, `gate/`, `mutants/`, `fixtures/`; Lean builds offline; TLC
runs a hello-world spec.

### S1 — Reference and targeted gate

Deliverables: `reference/impl.py`, monitors, tapes, mutants m1-m13,
`gate/replay.py`, `results/calibration.json`.

Exit: reference passes; every registered mutant reaches its intended
trigger and fails reproducibly; each monitor has an independent legal and
near-miss trace; replay is 3/3; abstract coverage and observed triggers
are reported separately.

### S2 — Formal feasibility

Deliverables: `reference/lean/`, `reference/tla/`, both fixed interfaces.

Exit: both build/check clean; one legal and one illegal trace are
discriminated end-to-end; gate runtime is measured; any changed formal
obligation is recorded before the freeze.

### S3 — Pilot

3 isolated runs, one per arm, excluded from analysis.

Exit: all three are scoreable; gate runtime, cap behaviour, and any
calibration decision are recorded; measurement reconciles; isolation
probes still fail.

Calibration response, fixed before the pilots:

- **Ceiling.** Two or more pilots pass the hidden gate: the problem is too
  easy. Apply the pre-registered harder tier (`K=1` everywhere, a third
  cell, zombie injection on every legal tape, `B=1000`), re-freeze, re-pilot.
- **Floor.** All three fail: inspect harness errors, cap exhaustion, and
  per-property outcomes before choosing. Allowed actions: fix harness
  defects and re-pilot; if failures are genuine and concentrated, apply
  the pre-registered easier tier (`K=2`, two cells, no zombie tape) and
  re-pilot; if failures are diverse and not cap-driven, keep the
  difficulty and proceed.
- No per-arm tuning, and no tier change after a scored run.

### S4 — Scored runs and report

9 frozen runs in randomized order; gate run blind by a process that has
not read the transcripts.

Deliverables: `results/REPORT.md` with per-run gate outcome, per-property
failures, formal outcome, cost, wall clock, cap hits, reproducible
counterexamples, and the before/after Python changes linked to formal
work.

Scope: Tessera, the chosen model, and the budget. No general claim about
formal methods.

---

## 10. Acceptance criteria

1. Reference passes the full hidden gate; all 13 mutants fail; replay is
   deterministic 3/3.
2. Every tape reaches its intended trigger; vacuous tapes are fixed.
3. No arm could read the gate, reference, mutants, or fixtures
   (probe-verified each run).
4. Workspace hash and `harness/` hash recorded and unchanged.
5. Tokens reconcile within 1%; wall clock recorded twice.
6. The report states model, versions, caps, seeds, and the exact gate
   invocation.
7. Formal claims are reported with the fixed statements, assumptions, and
   TLC bounds, separately from Python behaviour.

If the gate is wrong, the report says "inconclusive" rather than comparing
arms.

---

## 11. Budget

| Item | Estimate |
|------|----------|
| S0-S2 build | 4-6 focused days |
| Lean/TLC spike (riskiest) | 1-2 days |
| 12 runs (3 pilots + 9 scored) | ≤ 150 min and ≤ $8 each; up to $96 and 30 sequential hours at the caps |
| Expected spend | $20-50 if runs finish under the caps |
| Follow-up | deferred: full covering corpus, elaborate formal reference |

If the project needs a cut, defer the full covering corpus and the
elaborate formal reference until the targeted gate and validator spike
succeed. Preserve equal budgets and the three replicates.

The cost cap is a ceiling, not a target. Hitting it is a valid,
incomplete outcome.

---

## 12. Threats to validity

| Threat | Effect | Mitigation / statement |
|--------|--------|------------------------|
| Cooperative runtime, no threads | Tests protocol logic, not memory-model races | Scoped explicitly; optional stress adapter is future work |
| Cell-local visibility | Not atomic cross-cell visibility | Frozen as P1 decision agreement + P2 eventual apply; C1 is the acceptance tape |
| Formal artifact not a refinement proof | A dishonest validator could pass | Fixed statements, positive/negative traces, structural checks, separate authorship |
| Small n (3 per arm) | No significance | Report per-run outcomes; no p-value claim |
| One problem, one model | No generality | Stated; conclusions scoped to Tessera |
| Recall of the published bug | Confounds the comparison | Dressing, changed topology, fencing axis, recall probe |
| Machine load | Distorts H3 | Sequential runs, recorded load, median and range |
| Gate overfitting | Inflates all arms | Separately authored, hidden, calibrated on 13 mutants |
| Model coverage is not code coverage | A rare bug outside the tapes survives | Report observed triggers separately; randomized bias; limitation stated |
| Public tests insufficient | Interface failures | 8 public tests, one per property; pilot validates the stub |

---

## 13. Remaining questions for the review

1. Is cell-local visibility the right freeze, or should the benchmark
   require atomic cross-cell visibility and its own monitor? The frozen
   choice is cell-local with decision agreement (D10).
2. Is the 13-mutant calibration enough to defend the gate's sensitivity,
   given that the covering corpus is deferred?
3. Does the fixed-theorem interface approach discriminate a genuine proof
   from a vacuous one, or does it need a richer structural check?
4. Is the floor/ceiling calibration rule enough to keep the pilot honest
   without tuning the problem to the observed arms?

---

## 14. Decisions

| ID | Decision | Rationale | Alternative |
|----|----------|-----------|-------------|
| D1 | All arms emit Python; formal work is an additional required artifact | Comparable, blind-gateable | Lean-generated executable (rejected) |
| D2 | Cooperative deterministic runtime | Exact replay and forcing | Debugger-forced threads (rejected) |
| D3 | Lean proves safety + deadlock-freedom; no Python refinement | Honest scope | Safety-only if progress does not close |
| D4 | Formal artifacts scored on build + fixed statements + trace acceptance | Automated, non-vacuous | Human review (not reproducible) |
| D5 | Gate is property-based, not differential | Avoids reference coupling | Differential (rejected) |
| D6 | 3 arms × 3 reps | Measures variance | 3 × 1 (cheaper) |
| D7 | Fencing is a scored axis | Main anti-memorization device | Drop it if it makes everything fail |
| D8 | Docker `--network none` with a model relay; `unshare` unavailable (AppArmor); separate-host contingency | Answer isolation mandatory | Separate host (fallback B) |
| D9 | One action per step; acquire/mutate/release are separate steps | Keeps the slot-held-across-park bug reachable; no batch atomicity | Compound indivisible steps (rejected: removes the bug) |
| D10 | Cell-local visibility + decision agreement, not atomic cross-cell visibility | Frozen contract; C1 determines it | Atomic visibility (deferred, would need a new monitor) |
| D11 | Apply identity `(txn, cell)`, stable across epochs | Idempotent recovery; duplicate apply is distinguishable from conflicting decision | Per-epoch identity (rejected: hides duplicate apply) |
| D12 | Targeted gate and formal spike before full corpus | Review §3, §6 | Full corpus first (rejected: cost) |
| D13 | Calibration ceiling and floor fixed before pilots | Avoids tuning to arms | Ad hoc (rejected) |
| D14 | Formal evidence = fixed statements + trace fixtures, not refinement | Honest limit | Refinement proof (out of scope) |

---

## Appendix: review response map

| Review point | Where addressed |
|--------------|-----------------|
| §1 P1/P3 partial visibility and recovery tape | §1.4, §1.5 P1/P3, §1.6 C1, D10 |
| §1 P8 valid workload and illicit no vote | §1.5 P8, §5.3 m12, §1.6 C2 |
| §1 P5 start, fairness, crash, bound | §1.3 driver rules, §1.5 P5, §1.6 C3 |
| §2 step vs event; one cell; provenance; copies | §1.2 physics, §3 |
| §2 apply identity and repeated recovery | §1.4 apply identity, §1.5 P7, D11 |
| §3 small-gate calibration order | §5.1, S1, S2 |
| §3 mutant reconciliation and new mutations | §5.3 m1-m13 |
| §3 coverage vs observed triggers | §5.2, §12 |
| §4 fixed theorem interfaces and progress scope | §4.2, §4.3, D14 |
| §5 process evidence and before/after replay | §8, S4 |
| §5 ceiling and floor calibration | S3 |
| §6 order, deferral, budget | §0, §9, §11, D12 |
