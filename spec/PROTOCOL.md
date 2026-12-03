# Tessera protocol and fixture interface

This document fixes the client interface, the driver request vocabulary,
the closed trace vocabulary, the fixture interface used by consumers that
run their own implementation, and the run statuses.

## Client interface

A client call is executed by the driver as one request step; there is no
implementation callback into the harness. A `begin` call becomes
`Begin(txn, ts)`, a successful read becomes `ReadOk(txn, cell, key, value)`
after the value is known, an unsuccessful read becomes `Read(txn, cell,
key)`, a write becomes `Write(txn, cell, key)`, and the commit protocol
becomes `Prepare`, `Vote`, `Decide`, and `Apply`. `abort` becomes
`AbortCell`.

The client result shapes are:

- `Ok`, carrying the call's value; the call made observable progress.
- `Retry`, meaning no observable progress; the continuation is not runnable
  until a matching `Wake`.
- `Idle`, meaning a pump invocation returned without yielding a request.

A transaction is **started** when `begin` returns `Ok`; the corresponding
trace event is `begin`. A transaction is **resolution-requested** when
`commit` or `abort` is first issued. A request that cannot proceed emits
`read` and the continuation waits. A `Retry` is recorded as a `Park` step
followed by the task-only `Retry` sentinel, which emits no event and takes
no scheduler step.

Recovery is the `Recover()` request; the crash is the `Crash()` request.
`recover()` returns the new durable epoch and recovery is complete when it
returns. A pump invocation is the generator returned by the attached or
detached instance's `pump()`; each turn resumes it once and executes at
most one yielded request.

## Driver requests

A task yields one request per scheduler turn. The request vocabulary is
exactly:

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
no event and take no scheduler step. `RequestResolution` is legal only for
a transaction whose `Begin` already executed. `Retry` is legal only at the
end of the same turn in which a `Park` executed for that task; it suspends
the task until a matching `Wake`.

`Prepare`, `Apply`, `Decide`, and `AbortCell` require the named `owner` to
hold a lease slot. `Decide` targets the decision log; the other mutations
target the named cell. `Acquire` is non-blocking and returns the pool's
boolean. `Release` requires the owner to hold a slot.

## Trace vocabulary

TRACE_ACTIONS is closed: the fifteen actions and fields in the table below are the whole vocabulary.

Every event carries `seq`, `epoch`, and `action`, followed by that action's fields in the listed order. `decision` is `commit` or `abort`.

A successful read step emits `read_ok`; an unsuccessful read step emits `read`.

A trace is canonical JSON Lines with a contiguous `seq` starting at 1.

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

No action, field, or value is added or renamed. Decoding rejects unknown,
extra, or missing fields, a wrong type, a non-object line, and trailing
content; reading a trace additionally requires `seq` to start at 1 and be
contiguous.

## Fixture interface

An expectation is evaluated against a trace and the runtime's durable state, never against tape byte equality.

The fixture package exports:

- `Tape(id, summary, cells, keys, slots, seed, window, budget, tasks,
  stub_factory)`. `tasks` is a tuple of `TaskSpec(name, txn, call)`.
  `Tape.run()` constructs a fresh runtime, attaches an instance built by
  `stub_factory(runtime)` when one is supplied (otherwise an idle stub),
  registers the tasks in order, and runs the fair driver with seed `None`.
- `StubInstance(pump_script, recover_script)`. Its pump and recovery replay literal fixture requests. A stub replays literal fixture requests; it does not compute the protocol. It may read the runtime only to time a fault or a zombie step.
- `View(run, runtime, cells, keys)` and `Result(tape, runtime, driver,
  run)` with `view()`, `trace_bytes()`, `replay()`, and `failures()`.
- `Expectation(name, kind, predicate, detail)`, where `kind` is `trigger`
  or `observation`, and `Expected(id, status, max_steps, window,
  expectations)` with `evaluate(view)` returning a tuple of `Failure`
  values.
- `registry.FIXTURES`, the closed ordered tuple C1, C2, C3, T1, T2, T3,
  T4, T5 of `Fixture(tape, expected)`, and `registry.by_id(id)`.

A tape's Retry is recorded as `Park` followed by `Retry`.

Each fixture declares exactly one `trigger` expectation, the conjunction
described by its tape's trigger paragraph, and one or more `observation`
expectations. A trigger is never folded into an observation, so a fixture
cannot pass while its trigger step is absent.

Fixture conventions:

- A slot owner equals the acting transaction name, so holding a slot is
  observable from the trace.
- A failed read attempt emits `read`; a successful read emits `read_ok`.
- The driver seed is `None` (registration order, no shuffle); the runtime
  seed is `0`; the fairness window is `8`; the step budget is `2000`.
- No tape imports an implementation, gate, mutant, or bundle module, and
  no tape reads the clock, environment, network, or filesystem.

## Statuses

- `COMPLETED` — every task ended and every pump's last completed
  invocation was `Idle` with no live invocation and no unresolved
  resolution-requested transaction.
- `DEADLOCK` — no task is runnable, no pump has a live invocation, every
  pump's last completed invocation was `Idle`, and either a started,
  resolution-requested transaction is unresolved with no durable decision,
  or a started task can never run because no `Wake` source exists.
- `BUDGET_EXHAUSTED` — the scheduler reached its step budget first.
- `STALL` — a `Retry` without its same-turn `Park` witness, a pump yielding
  `Retry` or `RequestResolution`, a `RequestResolution` for an unbegun
  transaction or one repeated past its bound, or a request step that did
  not produce exactly one event; `error` names it.

A stall is not a slow run: it is a protocol misuse reported immediately,
not a budget outcome.
