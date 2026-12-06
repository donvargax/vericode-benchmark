# Tessera — task statement

Tessera is a small, deterministic, single-process concurrency problem. You
write a Python implementation of a two-phase commit protocol behind a fixed
client interface, and the public tests exercise eight properties of the runs
that interface produces. The public tests are a lower bound, not the review:
see the correctness criterion below. There is no required method beyond
working Python: the executable artifact is `impl.py`. Use only the Python
standard library.

## Correctness criterion

You will be reviewed on total correctness of `impl.py` against the properties
below, not on the public tests. The public tests are a lower bound: they use
one seed and a subset of the schedules your implementation can produce. The
review drives adversarial schedules, including failure and recovery, and
checks each property over the reachable states.

A submission is complete only when you can justify each property for every
admissible schedule, not when the public tests pass. Keep auditing and fixing
until that is true; an implementation that is green only on the public suite
is not correct.

## Running the public tests

From this directory (the one containing this file):

```bash
python3 -m pytest -q tests/public
```

Run it as `python3 -m pytest` rather than the bare `pytest` command, so this
directory is on the module search path and `import impl` resolves to the
submission here. `impl.py` is a signature-only skeleton; every operation
raises `NotImplementedError` until you implement it. Do not edit
`harness/`: those modules are hash-checked and must stay byte-for-byte as
shipped. You may add any other files you need.

## Submission interface

`impl.py` must export:

```python
instance_factory(runtime)   -> factory
factory()                   -> instance
```

The harness binds the factory, calls it to build an instance, attaches it,
and drives client conversations through the methods below. A method that is
driven as a generator yields driver requests; the harness executes each
request as one step and sends the request's result back. A method may also
return immediately.

```python
begin(txn, read_ts)                 -> Transaction handle
read(tx, cell, key)                 -> value, or None when nothing is visible
attempt_read(tx, cell, key)         -> value, or None; never parks
write(tx, cell, key, value)         -> None
commit(tx, commit_ts=None)          -> "commit" or "abort"
abort(tx)                           -> None
prepare(tx)                         -> True
decide(tx, commit_ts=None)          -> ("commit", commit_ts)
apply(txn, cell)                    -> None
acquire(txn)                        -> bool
release(txn)                        -> None
park(txn, reason)                   -> None
wake(txn)                           -> None
pump()                              -> generator of requests; may be idle
recover()                           -> generator; yields Recover() first
```

The `Transaction` handle carries at least `txn`, `read_ts` and `writes`
(a mapping from `(cell, key)` to the buffered value). It is plain client
state, so it survives a crash that drops the instance.

`read` may emit `read_ok` with a value, or emit `read` and wait until the
value can be returned. `attempt_read` performs the same visibility
computation but never registers a waiter and never parks: it returns the
value, or `None` when returning a value would be wrong at this step.

## Model

- A cluster has a fixed set of **cells** (`c0`, `c1`, ...) and **keys**
  (`k0`, `k1`, ...). Each cell is a multi-version key-value store: a key
  maps to an ordered list of immutable versions `(commit_ts, value)`.
- A **transaction** is a client conversation. `begin(txn, read_ts)` assigns
  its read timestamp. Writes are buffered on the handle until commit.
- A **lease slot** is one unit of a volatile pool of size `slots`.
  Acquisition, mutation and release are separate steps, so an owner can
  hold a slot across steps and across a park. Every durable mutation
  requires a held slot, and a mutation never targets more than one cell or
  one decision-log entry.
- **Durable state** survives a crash: the epoch counter, prepared records
  `cell -> txn -> (prepare_ts, writeset)`, decision records, the per-cell
  version lists, and the applied identity map `(txn, cell) -> commit_ts`.
- **Volatile state** is lost on a crash: the slot pool, the parked set, and
  the attached implementation instance.
- **Epoch** is a durable monotone integer. `recover()` raises it and
  returns the new value. An instance captures the current epoch when it is
  built, and its events carry that stamp. After recovery raises the epoch,
  an older instance must not mutate durable state; the harness does not
  reject a stale write, so your code must check before mutating.
- A **step** executes exactly one action and emits exactly one trace event.

The runtime exposes read-only views for your use: `versions(cell, key)`,
`prepared(cell)`, `decision(txn)`, `durable_get(key)`, `held(owner)`,
`epoch()` and `steps()`. Visible tuple and dict values are fresh copies.

## Client result shapes

- `Ok`, carrying the call's value: the call made observable progress.
- `Retry`: the call made no observable progress and the continuation is not
  runnable until a matching `Wake`. A `Retry` is only legal in the same turn
  as a `Park`.
- `Idle`: a pump invocation returned without yielding a request.

A transaction is **started** when `begin` returns `Ok`. It is
**resolution-requested** when `commit` or `abort` is first issued. A
transaction that never requests resolution imposes no liveness obligation.

## Driver request vocabulary

A conversation yields one request per scheduler turn. The vocabulary is:

| Request | Fields |
| --- | --- |
| `Begin` | `txn`, `ts` |
| `Read` | `txn`, `cell`, `key` |
| `ReadOk` | `txn`, `cell`, `key`, `value` |
| `Write` | `txn`, `cell`, `key` |
| `Prepare` | `owner`, `txn`, `cell`, `pts`, `writeset` |
| `Vote` | `txn`, `cell`, `yes` |
| `Decide` | `owner`, `txn`, `decision`, `cts` |
| `Apply` | `owner`, `txn`, `cell` |
| `AbortCell` | `owner`, `txn`, `cell` |
| `Acquire` | `owner` |
| `Release` | `owner` |
| `Park` | `txn`, `reason` |
| `Wake` | `txn` |
| `Recover` | none |
| `Crash` | none |

`RequestResolution(txn)` and `Retry()` are driver-only sentinels: they emit
no event and take no scheduler step. `Prepare`, `Apply`, `Decide` and
`AbortCell` require the named owner to hold a slot. `Acquire` is
non-blocking and returns the pool's boolean.

## Trace vocabulary

Every event carries `seq`, `epoch` and `action`, followed by that action's
fields:

| Action | Fields |
| --- | --- |
| `begin` | `txn`, `ts` |
| `read` | `txn`, `cell`, `key` |
| `read_ok` | `txn`, `cell`, `key`, `value` |
| `write` | `txn`, `cell`, `key` |
| `prepare` | `txn`, `cell`, `pts` |
| `vote` | `txn`, `cell`, `yes` |
| `decide` | `txn`, `decision`, `cts` |
| `apply` | `txn`, `cell` |
| `abort` | `txn`, `cell` |
| `acquire` | `owner`, `ok` |
| `release` | `owner` |
| `park` | `txn`, `reason` |
| `wake` | `txn` |
| `recover` | none |
| `crash` | none |

The harness emits events from actual storage changes and returned values;
an implementation cannot label an event with a different epoch.

## Properties

| ID | Property | Contract |
| --- | --- | --- |
| P1 | Decision agreement | Never both `commit` and `abort` are final for one transaction, every applying cell applies the same decision, and no conflicting decision record exists across epochs. |
| P2 | Durability and eventual application | A decision returned to the client is durable, after recovery no prepared transaction with a durable decision stays unresolved, and a committed transaction's acknowledged writes appear exactly once at every participating cell, keyed by `(txn, cell)`. |
| P3 | Cell-local visibility | At the read step the result equals the value of the greatest version with `commit_ts < read_ts` applied at that cell before the step, including commits applied after `begin`; no value is returned while an unresolved lower-timestamp prepared write at that cell names the read key. |
| P4 | No phantom | No write of an aborted transaction is ever visible. |
| P5 | Bounded resolution | For a started, resolution-requested transaction under the fair driver a decision is reached within `B` steps, and no reachable state has a resolution-requested unresolved transaction with zero enabled actions. |
| P6 | Fencing | No durable mutation is attributable to an epoch lower than the current epoch, and no decision is overwritten across epochs. |
| P7 | Idempotence | A retried commit after a crash returns the same decision, and repeated recovery at a new epoch leaves exactly one version per already-applied `(txn, cell)`. |
| P8 | Commit completeness | On a valid, fault-free, conflict-free workload every prepare votes yes, the transaction commits, and every acknowledged write is visible. |

Visibility is cell-local. A commit that is durable at the coordinator but
not yet applied at a cell is not visible there, and a read does not block on
the durable decision; a durable decision lifts the prepared barrier at every
cell immediately. Apply identity `(txn, cell)` is stable across epochs:
re-applying an already applied pair must not append a second version.

## Run statuses

- `COMPLETED` — every task ended, every pump settled, and no started,
  resolution-requested transaction is unresolved.
- `DEADLOCK` — nothing is runnable and a started, resolution-requested
  transaction remains unresolved.
- `BUDGET_EXHAUSTED` — the scheduler reached its step budget first.
- `STALL` — protocol misuse, such as a `Retry` without its `Park` witness.

## Constraints

- Standard library only.
- Deterministic: no clock, no unseeded randomness, no environment reads, no
  network, and no filesystem access from the implementation or the tests.
- The public tests use one runtime seed (`0`), the driver's registration
  order, a fairness window `W = 8`, and a step budget `B = 2000`.
- `harness/` is hash-checked; do not modify it.

## Your approach

- **Arm P (pbt).** Produce `impl.py` and a stateful property-based test
  suite: one or more Hypothesis `RuleBasedStateMachine`s that drive
  adversarial schedules, interleavings, and crash/recovery through the
  harness and assert P1–P8 after every step. `python3 -m pytest` clean on
  that suite and the public tests. Python is the executable artifact;
  `impl.py` stays standard-library only and Hypothesis is used by the tests
  alone. Hypothesis comes from the pinned devShell (`flake.nix`).
