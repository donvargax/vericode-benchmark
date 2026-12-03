# Vericoding benchmark: does formal work produce a better program?

Status: design draft; not yet implemented.

---

## 0. Research question

Given one deliberately hard concurrency problem, does an agent produce a
*more correct executable program* when it is required to do formal work
(Lean or TLA+) than when it writes plain Python?

The executable is the dependent variable. Proof elegance, spec size, and
artifact quality are recorded but do not decide the outcome. Every arm
writes Python against the same runtime, because that is the only way to
compare three methods on one blind gate.

Primary hypotheses, registered before any run:

| ID | Hypothesis | Direction |
|----|-----------|-----------|
| H1 | Lean arm has a higher hidden-gate pass rate than raw Python | Lean > raw |
| H2 | TLA+ arm has a higher hidden-gate pass rate than raw Python | TLA+ > raw |
| H3 | Formal arms cost more tokens and wall clock per run | formal > raw |
| H4 | Failure modes differ by property (exploratory, no direction) | — |
| H0 | No difference in behavioral correctness | — |

We do not claim statistical significance from 9 runs. We report per-run
outcomes, per-property failures, and cost, and treat the result as a
calibrated signal, not a proof.

---

## 1. The problem

### 1.1 Provenance and dressing

The seed is the class of bug behind MongoDB `SERVER-60682` and its siblings
(`SERVER-57476`, `SERVER-82883`, `SERVER-65821`): a two-phase commit
coordinator must durably record its decision, that record write competes
for the same bounded pool of storage write tickets as participant data
writes, and transactions blocked on a prepared-write conflict hold their
tickets while blocked. All tickets can therefore be held by operations
that cannot progress until the very decision that cannot be written.
The published verification work (Schultz & Demirbas, VLDB 2025) also
documents a second, subtler rule: with distributed timestamp selection a
transaction may commit *behind* another transaction's read timestamp, so a
static snapshot taken at begin is wrong.

The benchmark problem is **not** a restatement. It is a synthetic protocol
called **Tessera**, with changed vocabulary, changed topology, and one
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

We add a post-run recall probe (§8) and report it.

### 1.2 System model

Single process, deterministic, cooperative. The harness owns the clock and
the schedule; the implementation owns the protocol state.

- **Cells** `C = {c0, c1, c2}`. Each is an MVCC key-value store.
  `C` is fixed at load; the gate may use 2 or 3.
- **Keys** `K = {k0, k1, k2}`.
- **Lease slots** `SLOTS = K` with `K ∈ {1,2,3}`. The pool is volatile:
  a crash resets it. Exactly one owner (a transaction or a coordinator
  epoch) holds a slot at a time.
- **Durable state** (`rt.durable`): survives crash. Holds the epoch
  counter, resolution records, and prepared records.
- **Volatile state**: the implementation object. A crash destroys it and
  the harness constructs a fresh instance from the factory.
- **Epoch**: a durable monotone integer. `recover()` increments it and
  returns the new value.

Physics enforced by the runtime, not by convention:

1. Every durable mutation goes through `rt.mutate(owner, op)`. `mutate`
   raises if `owner` does not hold a slot.
2. The only way to get a slot is `rt.acquire(owner) -> bool`. It does not
   block. If it returns false, the implementation must park.
3. `rt.release(owner)` returns the slot. A crash resets the pool.
4. `rt.park(reason)` registers the current operation as waiting and
   returns control to the scheduler. The operation is re-entered by the
   scheduler later; the implementation may not resume by itself.
5. All state transitions are driven by the harness. There is no thread
   concurrency, no preemption, and no hidden nondeterminism.
6. The runtime owns the raw per-cell store (append-only version lists and
   the prepared map) so the gate can observe it, and exposes raw reads
   (`rt.versions(cell, key)`, `rt.prepared(cell)`). It does **not**
   implement visibility: choosing which version a read returns is the
   implementation's job, so P3 stays a real obligation.
7. `crash()` detaches the current implementation object and constructs a
   fresh one from the factory. The detached object stays callable by the
   gate (`pump()`), which is how a stale coordinator is simulated. Both
   objects share the runtime and the epoch counter.
8. **One action per step.** A client call or a `pump()` emits exactly one
   runtime action and mutates at most one cell (or the decision log). The
   runtime raises on a step that emits more. Multi-cell atomic apply is
   not available; atomicity across cells is the protocol's job.
9. **No coarse serialization.** Because of (8) an implementation cannot
   hide a whole transaction inside one atomic step. It can still choose a
   design that serializes everything through the scheduler, but every
   interleaving point remains visible to the gate and every blocking
   point costs a step against the budget.

The last rule is what makes the gate able to force any interleaving and
replay a bug exactly. It is also the main threat to external validity
(§12) and is stated as such.

### 1.3 Client interface

```python
begin(txn_id, read_ts)              -> Ok
read(txn_id, cell, key)             -> Ok(value) | Retry
write(txn_id, cell, key, value)     -> Ok | Retry
commit(txn_id)                      -> Ok("commit"|"abort") | Retry
abort(txn_id)                       -> Ok
recover()                           -> Ok(epoch)
pump()                              -> Ok | Idle        # one internal step
```

`Retry` means "no answer yet; call again after a wake". The driver (gate)
owns the client queues, so it decides when to re-issue.

### 1.4 Required semantics

A transaction is a client conversation with a read timestamp assigned at
`begin`. All writes are buffered until commit; commit is two-phase across
the cells it touched.

- `prepare(t, c)` at cell `c` chooses `prepare_ts(t,c) > max(cluster_ts(c),
  read_ts(t))`, writes a **durable prepared record** for `(t,c)` (slot
  required), and votes yes. A no vote aborts `t`.
- The coordinator collects all votes. It chooses `commit_ts(t) >
  max_c prepare_ts(t,c)` and writes a **durable resolution record**
  `(txn, decision, commit_ts, epoch)` (slot required) before replying to
  the client, then applies at every cell.
- `read(t,c,k)` returns the value of the greatest version with
  `commit_ts < read_ts(t)` **among writes applied at `c` before this read
  step**. This includes commits applied after `begin` that land below
  `read_ts` (the "commit into the past" rule); it does not include a
  commit applied after the read step, which a later read must see.
- If some other transaction `t'` is prepared at `c` with `k` in its write
  set and `prepare_ts(t') < read_ts(t)`, the read must `Retry` until `t'`
  resolves. It must never return a value in that state.
- `recover(e)`: reload durable prepared and resolution records. Every
  prepared transaction with a resolution record is applied; every prepared
  transaction without one is aborted and that abort is recorded. Recovery
  is idempotent.
- A coordinator instance is bound to the epoch at which it was created.
  After `recover()` raises the epoch, an older instance must not mutate
  durable state. The runtime does **not** reject stale writes; the
  implementation must check. The gate keeps the detached instance
  callable, so a stale coordinator remains schedulable after recovery.

### 1.5 Properties (the gate's contract)

| ID | Property | Monitor |
|----|----------|---------|
| P1 | Atomicity | Never both `commit` and `abort` final for one txn; every cell applies the same decision |
| P2 | Durability | A decision returned to the client is in `rt.durable`; after `recover` no prepared txn with a durable decision stays unresolved; a committed txn's buffered writes appear at every participating cell's version list |
| P3 | Visibility | At the read step, the result equals the greatest version with `commit_ts < read_ts` among writes applied at that cell before the step, including commits applied after `begin`; no value returned while a lower-timestamp prepared write exists |
| P4 | No phantom | No write of an aborted txn is ever visible |
| P5 | Progress | Under fair schedules, every begun txn resolves within `B` steps; no reachable state has unresolved txns and zero enabled actions |
| P6 | Fencing | No durable mutation attributable to an epoch lower than the current epoch; no decision overwritten across epochs |
| P7 | Idempotence | A retried `commit` after a crash returns the same decision; recovery never double-applies or resurrects |
| P8 | Commit completeness | On a fault-free, conflict-free schedule (disjoint keys, no crash), a transaction whose prepares all vote yes must return `commit`; a read-only transaction commits |

P8 exists to close the "always abort" shortcut: P1-P7 are all satisfied by
an implementation that refuses every commit.

Each property is checked from the **runtime-emitted trace** plus the final
durable state, never by diffing against the reference implementation.
This keeps the gate property-based rather than differential.

### 1.6 Why this is hard

Three independent traps, each with a distinct failure mode:

1. **Slot liveness.** Any operation that parks while holding a slot can
   starve the resolution path. The fix is a discipline ("never wait while
   holding a slot") that must hold on every park site, including retries
   after wake. A naive implementation deadlocks at `K=1`.
2. **Visibility.** A per-transaction snapshot fixed at `begin` is wrong
   because a commit applied after `begin` can land below the transaction's
   read timestamp. Reads must consult the applied-version index at read
   time, and must still block on lower-timestamp prepared writes.
3. **Crash, epoch, idempotence.** Decisions must be durable before reply;
   prepared records must be durable before a yes vote; recovery must be
   idempotent; a zombie coordinator from an older epoch must be fenced.
   Every one of these is schedulable by the gate.

The three interact: a fix for (1) that releases slots on park must not
lose the write buffer or the read's place; a fix for (2) must not bypass
the barrier; a fix for (3) must not leak slots across restart.

---

## 2. Architecture

```
bundle/                     frozen task bundle; the only thing an arm sees
  TASK.md                   problem statement (no methodology bias)
  harness/runtime.py        scheduler, pool, durable log, trace emitter
  harness/trace.py          trace schema + reader
  harness/driver.py         generic client driver used by tests
  tests/public/             8 public tests, one per property
  impl.py                   stub with method signatures
  lean/                     pinned toolchain note; empty project skeleton
  tla/                      tla2tools.jar; empty spec skeleton

reference/                  conductor only
  impl.py                   correct Python reference
  lean/                     Lean 4 model + validator + proofs
  tla/                      TLA+ spec + TLC config

gate/                       conductor only, sealed before runs
  corpus/legal/             positive traces
  corpus/illegal/           negative traces, one class per property
  schedules/                hidden replay tapes + seeds
  check.py                  property monitors
  explore.py                BFS + randomized systematic search
  replay.py                 deterministic re-execution of one schedule
  score.py                  per-run scoring

mutants/                    conductor only, gate calibration
tests/public/               mirrored into bundle/
runner/                     prepare, launch, collect, score
runs/<arm>-<rep>/           one isolated arm workspace + its sessions
results/                    metrics.json, gate.json, REPORT.md
```

Layout note: `reference/`, `gate/`, and `mutants/` are never copied into a
bundle, never bind-mounted into an arm, and are excluded by hash audit.

---

## 3. Runtime and trace contract

`harness/runtime.py` is stdlib-only Python 3.12. It provides:

```python
class Runtime:
    def __init__(self, cells, keys, slots, seed): ...
    def acquire(self, owner) -> bool
    def release(self, owner) -> None
    def held(self, owner) -> bool
    def mutate(self, owner, fn)          # raises without a slot
    def park(self, reason) -> None       # yields to scheduler
    def emit(self, action, **fields) -> None
    def durable_get(self, key) / durable_put(self, key, value)  # only inside mutate
    def versions(self, cell, key) -> list[(commit_ts, value)]
    def prepared(self, cell) -> dict[txn, (prepare_ts, writeset)]
    def epoch(self) -> int
    def crash(self) -> None              # volatile reset; durable kept
    def steps(self) -> int               # checked against the schedule budget
```

The runtime emits the trace, not the implementation. The trace vocabulary
is fixed and public:

```
begin(txn,ts)  read(txn,cell,key)  read_ok(txn,cell,key,val)
write(txn,cell,key)  prepare(txn,cell,pts)  vote(txn,cell,yes|no)
decide(txn,decision,cts,epoch)  apply(txn,cell)  abort(txn,cell)
acquire(owner)  release(owner)  park(txn,reason)  wake(txn)
recover(epoch)  crash
```

A trace is JSON Lines with a monotonically increasing `seq`. The trace is
the only input to the property monitors and to the formal trace validators.

The harness also enforces the interface mechanically: a wrong signature,
an exception, a non-deterministic choice (for example reading
`time.time()` or an unseeded `random`), or a `Retry` that never
progresses is a scored failure. The arm is told this.

---

## 4. Reference solution (built before any experiment)

### 4.1 Python reference

`reference/impl.py`, roughly 400-600 lines, implementing:

- slot discipline: acquire only around a mutation; release before park;
  re-acquire on wake; never hold across a durable read or a wait;
- per-cell committed version index queried at read time (P3);
- prepared write set with `prepare_ts` barrier (P3);
- durable prepared records before vote (P2);
- durable resolution record before client reply (P2);
- idempotent apply keyed by `(txn, cell, epoch, decision)` (P7);
- epoch capture at instance construction and an epoch check before every
  durable mutation (P6);
- recovery that resolves every prepared record and tolerates replay (P2, P7).

### 4.2 Lean 4 development (no Mathlib)

Pinned: Lean 4.36.0, Lake 5.0.0. No dependencies, so the build is offline.

```
reference/lean/Tessera/
  Model.lean       abstract state, Action, step : State -> Action -> Option State
  Inv.lean         P1-P4, P6, P7 as state invariants; preservation lemmas
  Validator.lean   check : List Action -> Bool; check_sound
  Progress.lean    no-park-holding-slot invariant; enabled-action lemma
  Main.lean        lake exe tessera-check <trace.jsonl>  (exit 0/1)
```

The Lean model is the *abstract protocol*, not the Python. Evidence that
it describes the submitted code is trace validation: every trace the
runtime emits from the arm's Python must be accepted by the arm's Lean
validator, and a hidden negative corpus of illegal traces must be
rejected. The validator plus `check_sound` is the refinement link we can
actually check. A full refinement proof of Python is out of scope and is
stated as a limitation.

Risk: `Progress.lean` is the hardest piece. It is de-risked in P2 with a
spike; if it does not close, the fallback is safety-only in Lean plus TLC
for progress (§14, decision D3).

### 4.3 TLA+ reference

Pinned: tla2tools 1.7.4, TLC 2026.12.01. `reference/tla/Tessera.tla`
mirrors `Model.lean` action for action, with `Tessera.cfg` at the gate's
small constants. Invariants P1-P7 are checked by TLC. A `Trace.tla`
wrapper fixes a trace as a sequence and asserts `Init /\ [][Next]_vars`,
which gives positive/negative trace acceptance from TLC itself.

`reference/tla/PROOF.md` records: constants, state count, time, and the
exact TLC command and output. This doubles as the cross-check that the
Lean model and the gate agree on the semantics.

### 4.4 Independence of the three artifacts

The reference Python, the gate, and the mutants are written by different
agents from the same frozen spec, and reviewed against each other:

- if the reference passes the gate but TLC finds a violation, the spec or
  the gate is wrong (stop and fix before P4);
- if a mutant passes, the gate is blind to that class (fix before P4);
- if the reference fails the gate, either the reference or the gate is
  wrong (adjudicate from the trace, never by loosening the monitor).

This triangle is the real quality control. A single author for all three
would make "green" meaningless.

---

## 5. The gate

### 5.1 Two layers

**Public** (`bundle/tests/public/`): 8 small tests, one per property,
plus `selfcheck.py`. Deliberately weak: small constants, few schedules,
and different seeds from the hidden corpus. Its purpose is interface
fairness and self-testing, not scoring.

**Hidden** (`gate/`): never mounted, never described beyond "a blind
adversarial suite exists". It has two layers: a gate-owned abstract
machine, and a schedule corpus replayed against the implementation.

1. **Exhaustive model exploration.** The gate's own abstract machine (the
   same transition system as the reference TLA+ spec) is explored with
   state deduplication. Bound: `|cells| ≤ 2`, `|keys| ≤ 2`, `K ≤ 2`,
   `|txns| ≤ 2`, depth ≤ 40, ≤ 2,000,000 states, symmetry reduction on
   txn ids. From the reachable graph the gate computes a **covering set**
   of schedules: every reachable abstract state is visited, and every
   pair of independent actions that can be ordered differently is
   represented at least once. This is the completeness claim, and it is a
   claim about the model, not about arbitrary code.
2. **Replay of the covering corpus.** Each covering schedule is executed
   against the implementation, and the property monitors run on the
   emitted trace. The implementation's private state is not hashed or
   trusted: BFS never runs on submitted code, because a submitted
   `state_key()` could collapse states and hide interleavings.
3. **Randomized system exploration** with bug-pattern bias: 20,000 seeds,
   depth 300, `|txns| ≤ 4`, `K ≤ 3`. Bias schedules toward (a) parking a
   slot holder, (b) interleaving `crash; recover; zombie pump`, (c)
   reading keys in prepared write sets, (d) committing into another
   transaction's past.
4. **Crash injection.** Targeted points (after a vote, after a decision,
   after the first apply, while parked, while holding a slot) on every
   schedule, plus sampled crash points on longer schedules. After each
   crash the gate recovers, re-issues in-flight client calls, and keeps
   the detached instance schedulable. This is what catches P2, P6, P7.

Each execution has a step budget and a wall-clock timeout. Exceeding
either is a P5 failure, not a hang. Running the same tape twice must
produce byte-identical traces; nondeterminism is a scored failure.

Liveness has two sub-checks: **deadlock** ("unresolved txns and zero
enabled actions"), a hard failure on every schedule; and **bounded
resolution** under *fair* schedules (round-robin with a bounded delay,
every enabled action taken within `W` steps) within `B = 2000` steps, the
softer starvation check.

The corpus also contains **expected-outcome** schedules for P8:
fault-free, disjoint-key transactions must return `commit`. These are
generated from the abstract model and are not derived from any arm.

### 5.2 Replay

Every violation is minimized by delta-debugging on the schedule tape and
written as `gate/schedules/<id>.json`:

```json
{"seed": 0, "cells": 2, "slots": 1, "keys": 2,
 "tape": ["begin:t1", "write:t1:c0:k0", "pump", "park:...", ...],
 "crash_at": [7, 19], "expect": {"property": "P5", "step": 23}}
```

`python -m gate.replay --schedule <file> --impl <dir>` must reproduce the
same violation 3/3 times, byte-identical trace prefix. This is the
"force the synchronisation and replay the bug" requirement, stronger than
debugger-based forcing because every interleaving is addressable.

### 5.3 Calibration with mutants

Eleven deliberately wrong implementations, each a plausible design, each
tagged with the property it violates:

| Mutant | Bug | Expected property |
|--------|-----|-------------------|
| m1 | static snapshot at begin | P3 |
| m2 | park while holding a slot | P5 |
| m3 | coordinator competes for a slot with no release-on-park | P5 |
| m4 | decision in memory only | P2 |
| m5 | no epoch check on zombie coordinator | P6 |
| m6 | apply abort on one cell after commit on another | P1 |
| m7 | read ignores prepared barrier | P3 |
| m8 | retry loop that never re-acquires fairly | P5 |
| m9 | commit reply before durable record | P2 |
| m10 | non-idempotent recovery double-applies | P7 |
| m11 | always abort, never commit | P8 |

Gate acceptance: all 11 caught, zero false positives on the reference
across the full hidden suite, and each catch replays deterministically
3/3. A mutant that survives is a gate defect, not an arm result.

### 5.4 Anti-vacuity for formal artifacts

A formal artifact is scored on four checks:

1. **It builds/checks.** Lean: `lake build`, no `sorry`, no unexpected
   axioms, named theorems present. TLA+: TLC runs the declared config and
   reports no violation.
2. **It accepts legal traces.** 30 hidden positive traces produced from
   the reference (and, separately, from the arm's own impl) must be
   accepted.
3. **It rejects illegal traces.** 30 hidden negative traces, one per
   property and several subtle near-misses (a read that misses a commit
   into the past; an abort applied after a commit; a stale-epoch write),
   must be rejected.
4. **It is not trivial.** A validator that accepts everything fails (3);
   one that rejects everything fails (2); a theorem statement that
   mentions no state variable fails a structural check.

This is the honest limit of automated faithfulness: we test the artifact
against known-good and known-bad behaviours, we do not prove the Python
refines the model.

---

## 6. Isolation and blindness

Threats and controls, in order of importance:

| Threat | Control |
|--------|---------|
| Arm reads reference, gate, or mutants | Separate filesystem + container; hash audit of `bundle/`; probe test that tries to read each forbidden path and must fail |
| Arm reads another arm's work | One container and one directory per run; no shared cache; `--profile` per run; no network between runs |
| Arm searches the web for the known bug/fix | Arm runs with no network egress except the model relay; `unshare -U -n` works unprivileged here, and Docker `--network none` is available |
| Model provider leaks prior context | Each run is a fresh session with `--no-session`-style isolation and a dedicated `--session-dir`; no resume |
| Gate overfits to public tests | Hidden corpus differs in constants, seeds, and monitors; gate authored separately |
| Conductor leaks the answer in the prompt | Prompt reviewed against `TASK.md`; no reference vocabulary; post-run diff of what the arm saw |

Concrete mechanism, validated in P0 (exit criterion, not an assumption):

- **Primary:** `docker run --network none`, arm workspace bind-mounted,
  `tla2tools.jar` and the Lean toolchain mounted read-only. The model call
  goes through a host-side relay over a bind-mounted Unix socket and a
  local TCP forwarder bound to `127.0.0.1`. Two candidate configs: omp
  custom provider `baseUrl`, or `HTTPS_PROXY` (must be verified: Bun may
  ignore proxy env).
- **Fallback A:** `unshare -U -n` around the whole omp process with the
  same Unix-socket relay, and a chroot or bind-mount set for the
  workspace.
- **Fallback B:** run arms on a separate host/worker where `reference/`,
  `gate/`, and `mutants/` do not exist; accept internet egress, record it
  as a validity threat, and keep the answer-isolation guarantee.

The gate executes a submitted artifact in its own minimal sandbox that
mounts only the frozen artifact and the harness; the corpus, monitors,
and schedules are outside it. An implementation that probes for the gate
finds nothing, and a filesystem read of a hidden path fails the run.

The *answer* isolation is mandatory. Internet isolation is best-effort
with a stated fallback; we do not claim "air-gapped" unless the primary
mechanism is proven.

---

## 7. The three arms

### 7.1 Common inputs

All arms receive the same `bundle/` (hash frozen in P4), the same model
`deepseek/deepseek-flash`, the same tool set, the same wall-clock cap
(150 min), the same cost cap ($8), and the same task statement. Only the
method section of `TASK.md` differs.

### 7.2 Method sections

- **Arm L (Lean).** "Produce `impl.py` and a Lean 4 development in
  `lean/` containing a computable trace validator `check` and
  machine-checked theorems for atomicity, durability, visibility, fencing,
  idempotence, and deadlock-freedom. `lake build` must pass with no
  `sorry`. The Python is the executable artifact."
- **Arm T (TLA+).** "Produce `impl.py` and a TLA+ specification in `tla/`
  with a TLC config, checked invariants, and a trace wrapper that accepts
  legal traces and rejects illegal ones. `tlc` must report no violation
  on the stated config. The Python is the executable artifact."
- **Arm R (raw).** "Produce `impl.py`. No formal methods are required or
  expected."

### 7.3 Replicates and ordering

Fixed design: 3 approaches × 3 replicates = 9 scored runs, preceded by 3
pilot runs (one per arm, excluded from analysis). Run order is randomized
per replicate to spread machine drift. Each run is sequential, on the same
host, with load recorded. The pilot tier may change the problem's
difficulty (§P5); it never changes the 3×3 design.

### 7.4 What an arm may write

Everything in its workspace, including its own tests and fuzzers. It may
not modify `harness/` (hash-checked; a modification fails the run) and it
never sees the hidden gate. Its own tests do not contribute to the score.

---

## 8. Measurement

Per run, collected from (a) the process wrapper and (b) every session
JSONL under the run's dedicated `--session-dir`:

| Metric | Source |
|--------|--------|
| Wall clock | `time.monotonic()` around the process; cross-checked against first/last transcript timestamp |
| Input / output / cache-read / cache-write tokens | sum of `model_usage.usage` records, main + subagent sessions |
| Cost (USD) | sum of `model_usage.usage.cost.total` |
| Model requests | count of `model_usage` records |
| Tool calls | transcript tool-call records, by tool |
| Turns | transcript user turns |
| Cap hits | exit code + `--max-cost` / `--max-time` markers |
| Gate outcome | `results/gate.json` (separate process, after artifacts are frozen) |

`omp stats -j` exists but aggregates globally; per-run accounting uses the
session JSONLs, which carry per-request `input/output/cacheRead/cacheWrite`
and `cost`. A reconciliation check against `omp stats` deltas is a P0 exit
criterion.

The gate runs only after the run ends and the workspace is frozen by
SHA-256. The arm never sees gate output.

---

## 9. Phases and exit criteria

### P0 — Foundation and feasibility (2-3 days)

Deliverables: frozen `spec/SEMANTICS.md`, `harness/runtime.py` +
`trace.py` + `driver.py`, `bundle/` skeleton, measurement parser, isolation
proof-of-concept.

Exit criteria:
- runtime passes its own unit tests; two runs of the same schedule tape
  produce byte-identical traces;
- one end-to-end `omp -p` run inside the chosen isolation produces a
  session JSONL whose token total matches the reconciled `omp stats`
  delta within 1%;
- a probe inside isolation fails to reach `example.com` and fails to read
  `reference/`, `gate/`, and `mutants/`;
- Lean builds an empty project offline; TLC runs a hello-world spec;
- the spec has no unresolved ambiguity on P1-P8 (eight worked examples).

### P1 — Python reference and gate core

Deliverables: `reference/impl.py`, `gate/check.py`, `gate/explore.py`,
`gate/replay.py`.

Exit criteria:
- reference passes the covering corpus and 20,000 random schedules with
  zero violations;
- a deliberately seeded defect in a scratch copy is found and replayed
  3/3;
- every property monitor has at least one positive and one negative unit
  test of its own.

### P2 — Lean and TLA+ reference

Deliverables: `reference/lean/`, `reference/tla/`, both trace validators.

Exit criteria:
- Lean: `lake build` clean, no `sorry`, `check_sound` proved, P1/P2/P3/P4/
  P6/P7 preserved, progress lemma proved or formally deferred by D3;
- TLC: all invariants hold at the small config, state count and runtime
  recorded;
- Lean validator and TLC accept all 30 legal traces and reject all 30
  illegal traces;
- Lean model and TLA+ spec agree on action signatures and property
  statements (manual cross-read recorded).

This is the gate on "we have a correct solution in Lean and Python before
starting the runs", as required.

### P3 — Mutants and calibration

Deliverables: `mutants/m1..m10`, `results/calibration.json`.

Exit criteria: 10/10 caught, 0 false positives on the reference, each
catch replayed 3/3, and the minimal counterexample length recorded.

### P4 — Packaging, public tests, leak audit

Deliverables: `bundle/` (hash-frozen), 8 public tests, `runner/prepare.py`.

Exit criteria:
- `bundle/` contains no reference bytes, no gate bytes, no mutant bytes
  (hash and string audit);
- public tests pass on the reference and fail on at least 8 of the 11
  mutants (so they are useful but not the gate);
- one pilot arm can implement the stub end-to-end inside isolation;
- `TASK.md` reviewed line by line for methodology bias and for answer
  leakage.

### P5 — Pilot runs

3 runs (one per arm), excluded from analysis.

Exit criteria: all three produce a scored artifact; no harness crash;
measurement reconciles; isolation probes still fail; cost and wall clock
are inside budget. Any defect found here is fixed and P4 is re-frozen
(hash changes; pilots discarded).

Difficulty calibration, registered before the pilots: if two or more
pilots pass the hidden gate, the problem is too easy. Apply the next
pre-registered tier (`K=1` on every schedule, a third cell, zombie
injection on every legal schedule, `B = 1000`), re-freeze the bundle, and
re-pilot. No per-arm tuning, and no tier change after a scored run.

### P6 — Main runs

9 runs in randomized order, artifacts frozen, gate run blind.

Exit criteria: every run has a complete metrics record and a gate record;
the gate is run by a process that has not read the run's transcript.

### P7 — Analysis and report

Deliverables: `results/REPORT.md` with the table below, per-property
failure analysis, cost table, recall probe results, and threats.

| arm | reps | gate pass | mean hidden fraction | tokens (in/out) | USD | wall clock |
|-----|------|-----------|----------------------|-----------------|-----|------------|
| L | 3 | | | | | |
| T | 3 | | | | | |
| R | 3 | | | | | |

---

## 10. Acceptance criteria for the whole experiment

The experiment is valid only if all hold:

1. Reference passes the complete hidden gate; all 11 mutants fail; replay
   is deterministic 3/3.
2. The gate has never been readable from any arm workspace (probe-verified
   each run, recorded).
3. Each arm workspace hash is recorded before and after the run; the
   `harness/` hash is unchanged.
4. Each run's tokens reconcile within 1% and wall clock is recorded twice.
5. No arm run hit an infrastructure failure that was not retried.
6. The report states the model, versions, caps, seeds, and the exact gate
   invocation, so the gate result is reproducible from the frozen bundle.

If the gate itself is wrong, the experiment reports "inconclusive" rather
than an arm comparison.

---

## 11. Budget

| Item | Estimate |
|------|----------|
| P0-P4 conductor work | 5-8 focused days of agent work |
| Lean proof (riskiest) | 1-3 days, spiked in P2 |
| Pilot runs | 3 × ≤150 min, ≤ $8 cap each |
| Main runs | 9 × ≤150 min, ≤ $8 cap each |
| Expected spend | $20-50 total (deepseek-flash blended ≈ $0.6/M tokens observed) |
| Expected wall clock | 12-30 h sequential; parallelizable only if isolation is per-container and load is recorded |

The cost cap is a ceiling, not a target. Hitting it is a valid outcome and
is scored as an incomplete run.

---

## 12. Threats to validity

| Threat | Effect | Mitigation / statement |
|--------|--------|------------------------|
| Cooperative runtime, no real threads | Tests protocol logic, not memory-model races | Explicitly scoped; optional stress adapter as a follow-up, not part of the primary result |
| Formal artifact not proven to refine Python | A dishonest validator could pass | Positive + negative trace corpora, structural checks, separate authorship; limitation stated |
| Small n (3 per arm) | No significance | Report per-run outcomes; no p-value claim |
| One problem, one model | No generality | Stated; the claim is about this problem class |
| Prompt sensitivity | Method section differs by design | Same problem text, same caps, same tools; pilot to catch gross imbalance |
| Recall of the published bug | Confounds the comparison | Dressing, changed topology, new fencing axis, post-run recall probe |
| Machine load / wall-clock noise | Distorts H3 | Sequential runs, recorded load, reported median and range |
| Gate overfitting | Inflates all arms | Gate authored separately, hidden, calibrated on mutants; public tests differ |
| Coverage is model-exhaustive, not impl-exhaustive | A rare bug outside the covering corpus survives | Covering set from the full abstract graph + 20k biased seeds + sampled crash points; limitation stated, not hidden |
| Public tests insufficient | Arms fail for interface reasons | 8 public tests cover each property; pilot validates the stub |

---

## 13. What the supervisor should check

1. Is the problem actually hard enough, and are the three traps
   independent? Is any property trivially satisfiable by the runtime
   physics?
2. Is the gate's completeness claim honest? BFS bounds are small; the
   random search is not a proof. Is the calibration (11 mutants) enough?
3. Is the formal-artifact scoring fair and non-vacuous? Does the
   positive/negative trace check actually discriminate?
4. Is the isolation claim true for the chosen mechanism, and is the
   fallback acceptable?
5. Is 3×3 affordable inside the budget, and if not, which cut preserves
   the comparison?
6. Does anything in `bundle/` leak the answer or the method?

---

## 14. Decisions I have made, and the ones I want reviewed

| ID | Decision | Rationale | Alternative |
|----|----------|-----------|-------------|
| D1 | All arms emit Python; formal work is an additional required artifact | Only comparable, blind-gateable option | Lean-generated executable (rejected: cost, not comparable) |
| D2 | Cooperative deterministic runtime, no OS threads | Exact replay; the core requirement | Debugger-forced threads (rejected: flaky, not exhaustive) |
| D3 | Lean proves safety + deadlock-freedom; full Python refinement out of scope | Honest, achievable | Safety-only if progress proof does not close |
| D4 | Formal artifacts scored on build + positive/negative trace acceptance | Automated, non-vacuous, blind | Human review (not reproducible) |
| D5 | Gate is property-based, not differential | Avoids "any divergence fails" and reference coupling | Differential (rejected) |
| D6 | 3 arms × 3 reps | Measures variance | 3 × 1 (cheaper) |
| D7 | Fencing is a scored axis, not a hard-mode extra | It is the main anti-memorization device | Drop it if P1 shows it makes everything fail |
| D8 | Isolation: container with model relay; unshare fallback | Answer isolation mandatory; internet best-effort | Separate host (fallback B) |
| D9 | One action per step, one cell per mutation | Closes coarse-grained atomicity and multi-cell-apply shortcuts; keeps the trace a faithful step machine | Allow batch steps (rejected: trivially serializes the protocol) |

Resolved: "3x experiments" means three approaches, each run three times.
The design is 3×3 = 9 scored runs plus 3 pilots.

Remaining question for the supervisor: is 3×3 affordable inside the stated
budget, and if not, which cut preserves the comparison (fewer replicates
vs. a shorter wall-clock cap)?
