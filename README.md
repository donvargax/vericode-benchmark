# Tessera benchmark

Does formal work produce a more correct executable program?

This repository is the pilot for that question. Three arms solve one
deliberately hard concurrency problem — **Tessera** — and every arm writes
Python against the same fixed interface. A blind property gate scores the
executable, so a proof, a model, or a trace checker never substitutes for a
behavioural result. The arms differ only in the method they are asked to use:

- **raw** — Python and the public tests.
- **TLA+** — Python plus a TLA+ specification checked with TLC.
- **Lean** — Python plus a machine-checked Lean 4 development.
- **pbt** — Python plus stateful property-based tests (Hypothesis
  `RuleBasedStateMachine`). A follow-up arm, added after rounds 1–2; see
  `PLAN.md` §7.

This is a pilot: one problem, one model, a small number of runs. Results are
reported per run; no significance claim is made.

## The problem

Tessera is a deterministic, single-process two-phase commit protocol. Clients
begin, read, write, commit and abort across MVCC cells; a bounded pool of
lease slots gates every durable mutation; instances crash and recover across
durable epochs. The implementation must hold eight properties under
adversarial schedules:

| ID | Property |
| --- | --- |
| P1 | Decision agreement |
| P2 | Durability and eventual application |
| P3 | Cell-local visibility, including the prepared barrier |
| P4 | No phantom write from an aborted transaction |
| P5 | Bounded resolution under the fair driver |
| P6 | Fencing across epochs |
| P7 | Idempotent apply and repeated recovery |
| P8 | Commit completeness on a valid workload |

The normative contract is `spec/SEMANTICS.md`; the request and trace
vocabulary is `spec/PROTOCOL.md`. The task statement an arm sees is
`bundle/TASK.md`.

## Layout

| Path | Contents |
| --- | --- |
| `bundle/` | The only tree mounted into an arm: task statement, harness, public tests, implementation stub, Lean and TLA+ skeletons. |
| `harness/` | Deterministic scheduler, slot pool, durable log, trace emitter, and fair driver. |
| `spec/` | Frozen Tessera semantics and protocol vocabulary. |
| `fixtures/` | Executable worked tapes C1–C3 and T1–T5 with expected observations. |
| `reference/` | Correct Python reference, Lean development, and TLA+ model. Never mounted into an arm. |
| `gate/` | Property monitors, legal/illegal trace corpus, and the targeted hidden tapes. |
| `mutants/` | Thirteen deliberately wrong implementations used to calibrate the gate. |
| `runner/` | Prepare, isolate, launch, measure, freeze, and score an arm. |
| `scripts/` | The repository gate and the remote dispatch helper. |
| `docs/` | Design handoff, result infographics, and their generators. |
| `tests/` | Repository tests, including the public suite mirrored into the bundle. |

`PLAN.md` is the pre-registered design and `ROADMAP.md` the build plan.

## Toolchain

The toolchain is pinned only by `flake.nix` and `flake.lock`:

- Python 3.12.16, with pytest and Hypothesis
- Lean 4.35.0 with Lake 5.0.0
- tlaplus 1.7.4 (TLC 2.19)
- OpenJDK 21

Do not pin a version anywhere else. Change `flake.nix` and regenerate the
lock.

### Remote-only formal work

`lake build`, `tlc`, `nix build`, and a building `nix develop` never run on
the development machine. They run on a named Cloud worker. The worker name,
zone, and transport path are run state supplied in the environment; they are
never committed.

`scripts/remote-ci.sh` stages a `.git`-free copy of one repository subtree,
copies it to the worker, archives the flake closure there, and runs the
command in the archived devShell.

```bash
scripts/remote-ci.sh reference/lean -- lake build
scripts/remote-ci.sh reference/tla -- tlc -config Tessera.cfg Tessera.tla
scripts/remote-ci.sh --report reference/lean
```

It requires `TESSERA_WORKER`, `TESSERA_WORKER_ZONE`, and
`TESSERA_GCLOUD_REMOTE` and refuses before running anything when one is
missing.

## The gate

```bash
bash scripts/ci.sh
```

The gate runs the local Python suite and then, for every formal directory
present (`reference/lean`, `reference/tla`, `bundle/lean`, `bundle/tla`),
prints the remote version report and dispatches that tree's build where a
build marker exists (`lakefile.toml`/`lakefile.lean` for Lean,
`Tessera.cfg` for TLA+). It exits nonzero when the local suite fails or a
remote build fails.

A formal directory present without the three dispatch variables is refused
with `ci: refused:` rather than silently skipped. There is no local
fallback.

The Python suite alone can be run directly:

```bash
python3 -m pytest -q
```

`python3 -m runner --help` lists the isolation and measurement stages.

## Scoring

An arm's `impl.py` is frozen by hash after its session ends. The hidden gate
then drives the targeted tapes against it: C1 (partial visibility and
recovery), C2 (conflict-free commit), C3 (single-slot parked contender), and
T1–T5 (slot starvation, commit into the past, prepared-write barrier, crash
after first apply, zombie pump after the epoch bump).

- A run's **tapes passed** is the number of those eight tapes it survives.
- **Total correctness** is 8/8.
- The public suite is a lower bound, never the score.
- The gate is calibrated against `mutants/m1`–`m13`; a surviving mutant is a
  gate defect, not an arm result.
- Formal artifacts are scored separately: build clean, fixed statements
  present, legal traces accepted, illegal traces rejected.

Isolation is Docker with `--network none`; model traffic goes through a host
relay. A probe must fail to read `reference/`, `gate/`, `mutants/`, and
`fixtures/` before an arm launches.

## Results

| Artifact | Contents |
| --- | --- |
| `docs/tessera-final-infographic.html` | Rounds 1–2: 18 runs, six per arm. |
| `docs/tessera-round1-infographic.html` | Round 1: nine runs. |
| `docs/gen_final_infographic.py` | Generator for the 18-run artifact. |

Round 3 (repetitions 7–9, nine runs) is a separate tranche. When it
completes, `docs/gen_rounds1_3_infographic.py` derives a 27-run aggregate
from the per-run transcript measurements; the rounds 1–2 artifacts are kept
as they are.

## Threats to validity

The runtime is cooperative, so this tests protocol logic rather than
memory-model races. Visibility is deliberately cell-local: the frozen
contract is decision agreement plus eventual application, not atomic
cross-cell visibility. A formal artifact is evidence about a model and
tested executions, not a refinement proof of the Python. The sample is
small and covers one problem and one model.

## License

Apache License 2.0. See `LICENSE`.

Copyright 2026 Scidonia Limited.
