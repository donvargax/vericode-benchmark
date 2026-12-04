# Tessera development roadmap

This roadmap turns `PLAN.md` into independently deliverable work items. It
covers the pilot: the frozen contract, the deterministic runtime, the Python
reference, the targeted gate, the Lean and TLA+ feasibility spikes, the task
bundle, and the runner. It does not cover the scored arm runs.

## Kickoff decisions

| Decision | Value |
| --- | --- |
| Collector branch | `dag/tessera` |
| Base revision | `origin/main` |
| Merge method | `merge` |
| Delivery | `branch` (no item pull requests) |
| CI policy | `advisory` |
| Gate | `bash scripts/ci.sh` |
| Final pull request | Not authorized |
| Default profile / workflow | `Standard` / `build-first` |

The collector is the integration branch. Items land on it by local merge;
`main` is not touched, and no pull request is opened.

## Remote-only compilation

Compilation and TLA+ never run on the development machine. Every `lake
build`, `nix build`, `nix develop` shell build, and `tlc` invocation runs on
a Cloud worker owned by the conducting session. The worker's name and zone
are supplied at dispatch; they are run state and do not appear here.

`scripts/ci.sh` enforces the rule: it always runs the Python tests locally,
and it refuses to report success for a formal tree unless the worker is
named. An item that edits `reference/lean/` or `reference/tla/` proves its
result through that script or an equivalent `gcloud-remote` call, and
reports the worker command and its output.

## Interfaces

| Id | Owner | Surface | Consumed by |
| --- | --- | --- | --- |
| `TRACE` | H1 | `harness/trace.py` | S1, R1, L1, T1, G1 |
| `RUNTIME` | H1 | `harness/runtime.py` | S1, R1, B1, G1, P1 |
| `DRIVER` | H1 | `harness/driver.py` | S1, R1, B1, G1, P1 |
| `SPEC` | S1 | `spec/SEMANTICS.md`, `spec/PROTOCOL.md` | R1, L1, T1, G1, B1 |
| `FIXTURES` | S1 | `fixtures/` | R1, L1, T1, G1 |
| `CI` | F1 | `scripts/ci.sh` | P1 |
| `GATE` | G1 | `gate/check.py`, `gate/replay.py` | M1 |

## Items

| Id | Title | Profile | Workflow | Depends on |
| --- | --- | --- | --- | --- |
| F1 | Nix toolchain and remote CI contract | Standard | build-first | — |
| H1 | Deterministic runtime and trace | Standard | build-first | — |
| S1 | Frozen contract and worked tapes | Assurance | build-first | H1 |
| R1 | Python reference | Assurance | build-first | H1, S1 |
| L1 | Lean model and trace checker | Assurance | lean-proof | H1, S1 |
| T1 | TLA+ model and trace wrapper | Assurance | build-first | H1, S1 |
| G1 | Monitors, replay, and targeted gate | Assurance | build-first | H1, S1, R1 |
| M1 | Mutant calibration | Standard | build-first | G1, R1 |
| B1 | Task bundle and public tests | Standard | build-first | H1, S1, R1, M1 |
| P1 | Isolation and measurement runner | Standard | build-first | F1, H1, B1 |

### F1 — Nix toolchain and remote CI contract

`nix develop` provides Python 3.12, Lean 4 with Lake, and TLA+ with a JVM.
`scripts/ci.sh` runs the Python suite locally, dispatches Lean and TLC to a
named worker, and fails rather than compiling locally when a formal tree
exists and no worker is named. `AGENTS.md` states the rule and the command
shape. This item establishes the only place the toolchain is pinned.

### H1 — Deterministic runtime and trace

The runtime separates a scheduler step from the event it emits: one action
per step, acquire/mutate/release as separate steps, one cell or one decision
log entry per mutation, copies on read, a volatile slot pool reset by a
crash, a durable epoch, and a detached instance that stays callable. The
driver implements the fairness and reissue rules. A recorded tape replays to
byte-identical traces.

### S1 — Frozen contract and worked tapes

`spec/SEMANTICS.md` fixes P1-P8 and the driver obligations;
`spec/PROTOCOL.md` fixes the client interface and the trace vocabulary.
`fixtures/` holds C1-C3 and T1-T5 as executable tapes with their expected
observations. Each tape reaches its intended trigger in the reference or a
mutant; a tape that passes without triggering is vacuous.

This item is deliberately the single width-1 level: the three approaches
consume one contract, and splitting it would duplicate the semantics each
of them is measured against.

### R1 — Python reference

The reference implements cell-local visibility, the prepared barrier and its
lifting on a durable decision, durability before reply, idempotent apply by
`(txn, cell)`, epoch fencing, and bounded resolution. It passes every
fixture and the gate's monitors.

### L1 — Lean model and trace checker

A computable `check : List Event -> Bool` over the public trace, fixed
theorem statements for agreement, durability, visibility, fencing,
idempotence, and completed-scenario progress, and a proof of
`check_sound`. Builds on the worker with no `sorry`.

### T1 — TLA+ model and trace wrapper

The TLA+ specification mirrors the Lean model action for action, TLC checks
P1-P8 at the frozen constants, and `Trace.tla` accepts legal and rejects
illegal traces. The TLC bounds, state count, runtime, and outcome are
recorded.

### G1 — Monitors, replay, and targeted gate

The gate monitors P1-P8 from runtime traces, replays any tape
deterministically three times, and runs C1-C3 and T1-T5. Every monitor has
an independent legal trace and a near-miss trace that fails for the intended
reason. Abstract coverage and observed triggers are reported separately.

### M1 — Mutant calibration

Thirteen deliberately wrong implementations, each tagged with the property
it violates and the tape that reaches it. All thirteen are caught, the
reference has no false positives, and every catch replays three times.

### B1 — Task bundle and public tests

The bundle contains the problem statement, the harness, eight public tests,
the implementation stub, and the Lean and TLA+ skeletons. Public tests pass
on the reference and fail on at least eight mutants. The bundle contains no
reference, gate, mutant, or fixture bytes.

### P1 — Isolation and measurement runner

The runner prepares a bundle, launches an isolated arm workspace, records
wall clock and per-request tokens from the session JSONL, and freezes the
artifact by hash before scoring. It proves the answer-isolation probes and
the remote-only compilation rule end to end.

## Sequencing

F1 and H1 are independent and start together. S1 follows H1 and is the only
serialized level. R1, L1, and T1 then run together on disjoint paths. G1
consumes R1 and the contract; M1 calibrates it; B1 packages the calibrated
gate; P1 wraps the frozen bundle. The serial tail is intentional: each item
consumes the previous item's artifact, and packaging a gate before it is
calibrated would make the public tests unverified.

## Plan of record

```json
{
  "version": 2,
  "collector": "dag/tessera",
  "base": "origin/main",
  "merge": "merge",
  "delivery": "branch",
  "ci": "advisory",
  "gate": "bash scripts/ci.sh",
  "interfaces": [
    {
      "id": "TRACE",
      "name": "trace schema and event vocabulary",
      "owner": "H1",
      "surface": ["harness/trace.py"]
    },
    {
      "id": "RUNTIME",
      "name": "deterministic runtime API",
      "owner": "H1",
      "surface": ["harness/runtime.py"]
    },
    {
      "id": "DRIVER",
      "name": "fair driver and reissue rules",
      "owner": "H1",
      "surface": ["harness/driver.py"]
    },
    {
      "id": "SPEC",
      "name": "frozen Tessera contract",
      "owner": "S1",
      "surface": ["spec/SEMANTICS.md", "spec/PROTOCOL.md"]
    },
    {
      "id": "FIXTURES",
      "name": "worked tapes C1-C3 and T1-T5",
      "owner": "S1",
      "surface": ["fixtures/"]
    },
    {
      "id": "CI",
      "name": "remote CI dispatch",
      "owner": "F1",
      "surface": ["scripts/ci.sh"]
    },
    {
      "id": "GATE",
      "name": "property monitors and replay",
      "owner": "G1",
      "surface": ["gate/check.py", "gate/replay.py"]
    }
  ],
  "settlements": [],
  "items": [
    {
      "id": "F1",
      "title": "Nix toolchain and remote CI contract",
      "outcome": "nix develop provides Python 3.12, Lean 4 with Lake, and TLA+ with a JVM; scripts/ci.sh runs Python locally and dispatches Lean and TLC to a named worker, refusing to compile locally when no worker is named; AGENTS.md states the rule.",
      "dependsOn": [],
      "ownedPaths": [
        "flake.nix",
        "flake.lock",
        "AGENTS.md",
        "scripts/ci.sh",
        "scripts/remote-ci.sh",
        ".gitignore"
      ],
      "overlap": "exclusive",
      "order": 1,
      "profile": "Standard",
      "workflow": "build-first",
      "evidence": [
        "remote nix develop reports python, lean, lake, and java versions",
        "TLC hello-world runs on the worker",
        "scripts/ci.sh refuses a formal build without a named worker",
        "bash -n on both scripts"
      ],
      "commit": "build: pin the Lean, Python, and TLA+ toolchain"
    },
    {
      "id": "H1",
      "title": "Deterministic runtime and trace",
      "outcome": "harness/runtime.py, trace.py, and driver.py provide the step/event scheduler, slot pool, durable log with copies, trace emission, detached-instance crash model, and fair driver; a recorded tape replays to byte-identical traces.",
      "dependsOn": [],
      "ownedPaths": ["harness/", "tests/harness/"],
      "overlap": "exclusive",
      "order": 2,
      "profile": "Standard",
      "workflow": "build-first",
      "evidence": [
        "unit tests for acquire, release, park, wake, crash, and epoch",
        "same-tape determinism asserted twice",
        "versions and prepared records returned as copies",
        "one-event-per-step and one-target-mutation assertions"
      ],
      "commit": "harness: add the deterministic scheduler and trace"
    },
    {
      "id": "S1",
      "title": "Frozen contract and worked tapes",
      "outcome": "spec/SEMANTICS.md and spec/PROTOCOL.md fix P1-P8, the driver rules, and the expected observations; fixtures/ holds executable C1-C3 and T1-T5 tapes with their expected outcomes.",
      "dependsOn": ["H1"],
      "consumes": ["TRACE", "RUNTIME", "DRIVER"],
      "ownedPaths": ["spec/", "fixtures/", "tests/fixtures/"],
      "overlap": "exclusive",
      "order": 3,
      "profile": "Assurance",
      "workflow": "build-first",
      "evidence": [
        "each fixture reaches its intended trigger",
        "C1, C2, and C3 assert their expected observations",
        "fixture bytes are stable across two runs"
      ],
      "commit": "spec: freeze the Tessera contract and worked tapes"
    },
    {
      "id": "R1",
      "title": "Python reference",
      "outcome": "reference/impl.py implements cell-local visibility, the prepared barrier and its lifting, durability before reply, idempotent apply by (txn, cell), epoch fencing, and bounded resolution; it passes every fixture.",
      "dependsOn": ["H1", "S1"],
      "consumes": ["TRACE", "RUNTIME", "DRIVER", "SPEC", "FIXTURES"],
      "ownedPaths": ["reference/impl.py", "tests/reference/"],
      "overlap": "exclusive",
      "order": 4,
      "profile": "Assurance",
      "workflow": "build-first",
      "evidence": [
        "C1-C3 and T1-T5 pass",
        "no-park-holding-slot invariant asserted",
        "repeated recovery leaves exactly one version per applied pair",
        "same-tape replay is deterministic"
      ],
      "commit": "reference: implement the Tessera reference protocol"
    },
    {
      "id": "L1",
      "title": "Lean model and trace checker",
      "outcome": "reference/lean builds on the worker with no sorry, provides a computable check over the public trace and fixed theorem statements, and proves agreement, durability, visibility, fencing, idempotence, and completed-scenario progress.",
      "dependsOn": ["H1", "S1"],
      "consumes": ["TRACE", "SPEC", "FIXTURES"],
      "ownedPaths": ["reference/lean/", "tests/lean/"],
      "overlap": "exclusive",
      "order": 5,
      "profile": "Assurance",
      "workflow": "lean-proof",
      "evidence": [
        "remote lake build clean with no sorry",
        "print-axioms output for every closed theorem",
        "legal traces accepted and illegal traces rejected",
        "fixed interface statements match the approved text"
      ],
      "commit": "lean: model the Tessera protocol and check traces"
    },
    {
      "id": "T1",
      "title": "TLA+ model and trace wrapper",
      "outcome": "reference/tla builds on the worker; TLC checks P1-P8 at the frozen constants; Trace.tla accepts legal traces and rejects illegal ones; bounds, state count, and runtime are recorded.",
      "dependsOn": ["H1", "S1"],
      "consumes": ["TRACE", "SPEC", "FIXTURES"],
      "ownedPaths": ["reference/tla/", "tests/tla/"],
      "overlap": "exclusive",
      "order": 6,
      "profile": "Assurance",
      "workflow": "build-first",
      "evidence": [
        "remote TLC run reports no violation",
        "legal and illegal trace discrimination",
        "state count and runtime recorded"
      ],
      "commit": "tla: model the Tessera protocol and check traces"
    },
    {
      "id": "G1",
      "title": "Monitors, replay, and targeted gate",
      "outcome": "gate/ monitors P1-P8 from runtime traces, replays any tape deterministically three times, and runs C1-C3 and T1-T5; every monitor has an independent legal trace and a near-miss trace, and a vacuous tape is detected.",
      "dependsOn": ["H1", "S1", "R1"],
      "consumes": ["TRACE", "RUNTIME", "DRIVER", "SPEC", "FIXTURES"],
      "ownedPaths": ["gate/", "tests/gate/"],
      "overlap": "exclusive",
      "order": 7,
      "profile": "Assurance",
      "workflow": "build-first",
      "evidence": [
        "reference passes the targeted gate",
        "each monitor has a legal and a near-miss trace",
        "replay is identical 3/3",
        "every tape reaches its intended trigger"
      ],
      "commit": "gate: add the property monitors and deterministic replay"
    },
    {
      "id": "M1",
      "title": "Mutant calibration",
      "outcome": "mutants/m1 through m13 each fail their intended property, reach the intended trigger, and replay 3/3; the gate reports 13/13 with no false positives on the reference.",
      "dependsOn": ["G1", "R1"],
      "consumes": ["GATE"],
      "ownedPaths": ["mutants/", "tests/mutants/"],
      "overlap": "exclusive",
      "order": 8,
      "profile": "Standard",
      "workflow": "build-first",
      "evidence": [
        "13/13 mutants caught",
        "trigger reached for every mutant",
        "replay 3/3 for every catch",
        "zero false positives on the reference"
      ],
      "commit": "mutants: calibrate the gate against thirteen defects"
    },
    {
      "id": "B1",
      "title": "Task bundle and public tests",
      "outcome": "bundle/ is the frozen arm input with TASK.md, the harness, eight public tests, the stub, and the Lean and TLA+ skeletons; public tests pass on the reference and fail on at least eight mutants, and the bundle contains no reference, gate, mutant, or fixture bytes.",
      "dependsOn": ["H1", "S1", "R1", "M1"],
      "consumes": ["RUNTIME", "DRIVER", "SPEC"],
      "ownedPaths": ["bundle/", "tests/public/", "tests/bundle/"],
      "overlap": "exclusive",
      "order": 9,
      "profile": "Standard",
      "workflow": "build-first",
      "evidence": [
        "bundle hash recorded",
        "public tests pass on the reference",
        "at least eight mutants fail the public tests",
        "no forbidden bytes in the bundle"
      ],
      "commit": "bundle: package the arm task"
    },
    {
      "id": "P1",
      "title": "Isolation and measurement runner",
      "outcome": "runner/ prepares a bundle, launches an isolated arm workspace, records wall clock and per-request tokens from the session JSONL, and freezes the artifact by hash before scoring; the answer-isolation probes fail as required.",
      "dependsOn": ["F1", "H1", "B1"],
      "consumes": ["RUNTIME", "DRIVER", "CI"],
      "ownedPaths": ["runner/", "tests/runner/"],
      "overlap": "exclusive",
      "order": 10,
      "profile": "Standard",
      "workflow": "build-first",
      "evidence": [
        "one dry-run workspace is prepared and hashed",
        "token totals reconcile within one percent",
        "probes cannot read the reference, gate, mutants, or fixtures",
        "a formal tree is refused without a worker"
      ],
      "commit": "runner: add the isolated arm launcher and measurement"
    }
  ]
}
```

## Open decisions

Cell-local visibility is the frozen contract (C1). If that is later rejected,
S1 and every consumer re-open; it is not an amendment to a single item.
