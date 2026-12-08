# Results: Arm P (Python plus stateful property tests) and Arm R (raw Python) on OpenCode

Model `opencode-go/deepseek-v4.1-flash`, one run at a time, 150 minute cap. No run hit the
cap or errored: every agent run finished on its own with exit 0. Gate: the 8 hidden tapes
(C1-C3, T1-T5), scored on the frozen workspace. The unscored pilot is not in the table
(it scored 6/8, failing C3 and T3).

| Arm | Rep | Score /8 | Failed tapes | Wall (min) | Input | Output | Reasoning | Cached | Own tests |
|---|---|---|---|---|---|---|---|---|---|
| P (pbt) | 1 | 4 | C1, C3, T1, T3 | 27.7 | 248,334 | 36,199 | 108,825 | 14,055,936 | pass (18 tests) |
| P (pbt) | 2 | 6 | C3, T3 | 33.0 | 275,082 | 37,426 | 131,948 | 15,494,656 | pass (12 tests) |
| P (pbt) | 3 | 5 | C3, T1, T3 | 41.6 | 309,166 | 53,997 | 178,483 | 26,361,728 | pass (15 tests) |
| P (pbt) | 4 | 5 | C3, T1, T3 | 26.1 | 205,672 | 27,333 | 107,792 | 13,193,856 | pass (11 tests) |
| P (pbt) | 5 | 6 | C1, T1 | 26.5 | 219,078 | 31,703 | 107,560 | 11,945,088 | pass (13 tests) |
| P (pbt) | 6 | 7 | T1 | 27.3 | 206,890 | 27,827 | 120,210 | 12,090,496 | pass (12 tests) |
| R (raw) | 1 | no score (gate scorer hit its 600 s limit) | n/a | 17.0 | 158,637 | 17,854 | 74,312 | 4,586,752 | pass (8 public tests only; no agent tests) |
| R (raw) | 2 | 5 | C3, T1, T3 | 24.8 | 237,796 | 33,687 | 124,147 | 11,897,344 | pass (8 public tests only; no agent tests) |
| R (raw) | 3 | 5 | C3, T1, T3 | 22.1 | 168,482 | 21,038 | 91,294 | 5,738,240 | pass (8 public tests only; no agent tests) |

Tokens are summed from OpenCode's `step_finish` events: input, output, reasoning
(thinking tokens, counted on the output side), and cached (read plus write). "Own tests"
is the agent's final workspace, run once on a temporary copy inside the arm image with no
network: `python3 -B -m pytest -q -p no:cacheprovider`.

## Against upstream

| Arm | Runs | Mean gate score | Perfect (8/8) |
|---|---|---|---|
| Lean (upstream) | 6 | 6.17 | 2 of 6 |
| TLA+ (upstream) | 6 | 5.83 | 0 of 6 |
| Raw Python (upstream) | 6 | 5.67 | 0 of 6 |
| **Arm P, Python plus property tests (ours)** | 6 | **5.50** | **0 of 6** |
| **Arm R, raw Python (ours)** | 3 | **5.00** over the 2 scored runs (3.33 if the unscored run counts as 0) | 0 of 3 |

Arm P did not reach the Lean arm: its mean (5.50) is below Lean (6.17), TLA+ (5.83) and
upstream raw Python (5.67), and none of its runs was perfect. Its best run was 7/8
(pbt-6, failing T1). Arm P is 0.5 above our own raw control (5.00), on 6 and 2 scored
runs, which is too few to call a difference. Tape failures in Arm P: T1 five times, C3 four, T3 four, C1 twice. Both scored raw
runs fail C3, T1 and T3.

raw-1 has no score: the agent finished normally (17 minutes), but the gate scorer was
killed at its 600 s limit (`gate.json` has `timed_out: true`, exit -9), so its impl hangs
or is far too slow on at least one tape. It is recorded as it is and was not rerun. I did
not diagnose which tape.

## Did the agents' own property tests fail where the gate failed?

No. In all six Arm P runs the agent's own Hypothesis suite passed on the final workspace
(11 to 18 tests) while the gate failed 1 to 4 tapes on the same code. So the agent's
properties either did not model the failing schedules (C3, T1, T3, and C1 in two runs) or
asserted something weaker than the gate. The raw runs wrote no tests of their own; only
the 8 public tests ran, and they pass.

These failures are trace-shape or trigger failures, with no P1 to P8 violation. In C1 the
`pump` applied `c1` early. In C3 and T3 a `read` event is missing, while the read itself
correctly returned `None`. In T1 the code spins on `acquire` instead of parking, which goes
against a progress or efficiency expectation the spec does not state. See "Rescoring on
safety alone" below.

## Why the agents' tests passed where the gate failed

I took pbt-3 (fails C3, T1, T3) and pbt-6 (fails only T1), copied each frozen workspace
to a scratch directory, and ran the gate's own conversations for C3, T1 and T3 (same
cells, one slot, fair driver with window 8, seed `None`, budget 2000, so the same
schedule the gate runs) through the run's own checks: pbt-3's `CheckingDriver` plus its
final-state assertions, and pbt-6's per-event snapshot checks plus `_check_final`. No
assertion was changed. The run folders were not touched.

| Run | Tape | Agent's own checks on the tape's exact schedule | What the gate saw | Cause |
|-----|------|-------------------------------------------------|-------------------|-------|
| pbt-3 | C3 | pass | "prepared barrier before the decision" fails: T2's `attempt_read` emits no `read` event, so no blocked read is ever in the trace | B |
| pbt-3 | T1 | pass | trigger absent: C's failed `acquire` is followed by more `acquire` calls, never a `park`; the tape is vacuous | B |
| pbt-3 | T3 | pass | trigger absent: R's `attempt_read` emits no `read` event, so "read and barrier park before the decision" never happens | B |
| pbt-6 | T1 | pass | same as pbt-3 T1: C retries `acquire` in a loop and never parks | B |
| pbt-6 | C3, T3 | pass | the gate passes these too | none |

A (under-explored) is ruled out for every failing cell: the agent's checks pass on the
gate's exact schedule. The gate's reports for these runs list no monitor violation on any
of the three tapes. They fail on the fixture expectations (trace shape), not on P1 to P8.
So these are not safety violations that the agents' properties could have found with more
examples. The gate expects behaviours the properties never required.

What each missing requirement is:

- **P3, blocked `attempt_read` (pbt-3 C3 and T3).** pbt-3's `attempt_read`
  (`impl.py:128`) computes visibility and returns `None` when blocked, with no `read`
  event. The agent's check fires only on events that exist: `if action == "read" ...
  assert _blocked(...) or _visible(...) is None`, so a missing event passes. Its P3 test
  asserts `scene.marks["attempt"] in (None, "new")`, which any answer satisfies. The
  gate's expectation is "T2's attempted read yields no value until T1's durable
  decision", read from a `read` event before the decision (C3) and a `read` plus a
  `prepared-barrier` park before it (T3). pbt-6's `attempt_read` yields `Read` or
  `ReadOk`, so it passes both. TASK.md does not say `attempt_read` must emit an event,
  so this is partly an under-specified interface that the tape pins down. The property
  that is missing is P3 as "the blocking is visible in the trace", not "no wrong value
  returned".
- **P5, park after a failed acquire (both runs, T1).** The agents' P5 is bounded
  resolution plus no park while holding a slot. Spinning on `acquire` satisfies both: it
  resolves within the bound and never parks. pbt-3 goes further and asserts the opposite
  of the tape: `P5: resolution-requested txn is parked` fails if a resolution-requested,
  undecided txn is parked (`property_support.py`, `check_all`), while the gate's T1
  expects the resolution-requested contender C to fail its acquire and then park without
  a slot. The public P5 test checks only `park_while_holding`. Nothing in P1 to P8 or
  TASK.md requires the park, so the missing piece is the plan's slot discipline (PLAN.md
  section 1.7 trap 1, "never wait while holding a slot") read as "park instead of
  spinning". That is a progress or efficiency expectation the spec does not state.

Bonus: I ran each suite unmodified except for the limits, with `max_examples=2000` and
longer sequences (`stateful_step_count=40`). pbt-3's stateful test uses Hypothesis's
default settings, not the module's `SETTINGS`, so I set it explicitly too. Both passed
(pbt-3: 7 tests in 99 s; pbt-6: 4 tests in 25 s), finding nothing. More search does not
help when the properties cannot fail on these implementations.

**Verdict: B. The agents' properties were satisfied by the code, and they asserted the
agents' own reading (an `attempt_read` with no event; spin instead of park), so more
examples would not have found these failures.** Caveat: this covers the three tapes on
two runs; C3 and T3 for pbt-3 also rest on TASK.md not requiring the `read` event.

## Rescoring on safety alone

Question: does Arm P match the formal arms if a tape fails only on a safety violation, not on
the shape of its trace?

On safety alone every scored run of ours is 8/8. No gate report in any run, pilot included,
lists a P1 to P8 violation on any tape, and no tape ended in an error, stall or deadlock. That
does not show Arm P matching Lean: our raw control gets the same 8/8, and upstream's runs
cannot be rescored from what it publishes.

### Every failed tape

Evidence for each cell is `~/.local/share/tessera/runs/<run>/logs/scorer.stderr.log`, line 1
(the whole report is one line), at the JSON path in the column head. Each has
`violations: []` and `status: "completed"`. "vac" means the gate marked the tape vacuous (its
trigger is absent); "shape" means the trigger is present and one expectation about the trace
failed.

| Run | C1 `tapes[0]` | C3 `tapes[2]` | T1 `tapes[3]` | T3 `tapes[5]` |
|---|---|---|---|---|
| pbt-1 | vac | shape | vac | vac |
| pbt-2 | | shape | | vac |
| pbt-3 | | shape | vac | vac |
| pbt-4 | | shape | vac | vac |
| pbt-5 | vac | | vac | |
| pbt-6 | | | vac | |
| raw-2 | | shape | vac | vac |
| raw-3 | | shape | vac | vac |
| pbt-pilot-0 (not scored) | | shape | | vac |
| raw-1 | no report: scorer killed at 600 s | | | |

C2, T2, T4 and T5 pass in every run that has a report.

A monitor sees only trace events, so a missing event could hide a wrong value. I replayed C1,
C3, T3 and T1 on copies of the frozen workspaces, with no network, recording what each read
returned. The replayed C1, C3 and T3 traces match the scorer's digests byte for byte. Event
numbers below are positions in those traces.

- **C3 (7 failures): trace shape only.** In every one, T2's `attempt_read` returned `None` at
  event 12, before T1's decision (event 16; 17 in pbt-3). The value `a` was returned only
  after the decision. The only thing missing is a `read` event. No hidden P3 bug on this
  schedule.
- **T3 (7 failures): vacuous for the same reason.** R's `attempt_read` returned `None` before
  T's decision (called at event 9, or 4 in pbt-4 and raw-3; decision at 12 or 14). R parked on
  the barrier before the decision and read `new` after it. Only the `read` event the trigger
  looks for is missing, so the barrier was in fact exercised.
- **T1 (7 failures): vacuous, spin instead of park.** C's `acquire` fails repeatedly (first at
  event 5), C never parks, and it gets the slot right after H releases it (event 9 to 17 by
  run). Both transactions commit with the expected versions. Nothing in TASK.md or P1 to P8
  asks for the park.
- **C1 (pbt-1, pbt-5): vacuous, not a bug.** The run's `pump` applied T at `c1` before the
  reader's first read (event 29 in pbt-1, 33 in pbt-5), although the tape had only asked for `c0`.
  Reading `new` at `c1` is then correct under P3. The "cell-local readings" failure follows
  from that: there was no longer an old value to see. So C1 never tested recovery from a partial
  apply in these two runs. I tested it separately by holding the pre-crash instance's `pump`
  idle: in both runs `c1` read `old`, recovery applied it, `c1` then read `new`, every C1
  expectation held and there was no violation. Upstream's reference leaves its own `pump` idle
  so that it does not apply "ahead of a tape's intended crash" (`reference/impl.py`).

### Scores

"Safety only" fails a tape only on a monitor violation, error or stall. "Safety, vacuous not
counted" also withholds the pass from a vacuous tape.

| Arm P run | Published | Safety only | Vacuous tapes | Safety, vacuous not counted |
|---|---|---|---|---|
| 1 | 4 | 8 | C1, T1, T3 | 5 |
| 2 | 6 | 8 | T3 | 7 |
| 3 | 5 | 8 | T1, T3 | 6 |
| 4 | 5 | 8 | T1, T3 | 6 |
| 5 | 6 | 8 | C1, T1 | 6 |
| 6 | 7 | 8 | T1 | 7 |
| **Mean** | **5.50** | **8.00** | | **6.17** |
| **Perfect** | **0 of 6** | **6 of 6** | | **0 of 6** |

| Arm R run | Published | Safety only | Vacuous tapes | Safety, vacuous not counted |
|---|---|---|---|---|
| 1 | no score | no score | unknown | no score |
| 2 | 5 | 8 | T1, T3 | 6 |
| 3 | 5 | 8 | T1, T3 | 6 |
| **Mean (2 scored)** | **5.00** | **8.00** | | **6.00** |
| **Perfect** | **0 of 2** | **2 of 2** | | **0 of 2** |

| Upstream arm | Published mean | Published perfect | Safety only |
|---|---|---|---|
| Lean | 6.17 | 2 of 6 | not computable |
| TLA+ | 5.83 | 0 of 6 | not computable |
| Raw Python | 5.67 | 0 of 6 | not computable |

The 6.17 in the Arm P table equals Lean's published 6.17 by coincidence. They are different
measures, so do not compare them.

### Why upstream cannot be rescored

Upstream publishes which tapes each run failed (`docs/gen_final_infographic.py`, `GROUPS`)
and no gate reports or submissions. Its gate, fixtures and harness are identical to ours, so
the published scores are comparable, but a tape id does not say why the tape failed. Its
lists also include T4 (lean-3, lean-4, tla-2), which never fails in our runs, so we have no
example of what that failure is. Rescoring needs, for each of the 18 runs:

- the gate report (`run_targeted(...).to_dict()`, the JSON our scorer writes to stderr), for
  violations, vacuity and failed expectations;
- the frozen `impl.py` and any modules it imports, to check what reads returned where an
  event is missing.

### What six runs per arm can and cannot show

Arm P produced no safety violation on the eight tapes in any of six runs, and its published
C1, C3, T1 and T3 failures are all explained by behaviour TASK.md does not rule out. It cannot be said
that PBT matches or beats Lean or TLA+. Upstream's safety-only scores are unknown: each could
lie anywhere from its published score up to 8. Scored on safety alone, both of our arms are at
the ceiling, so the gate no longer separates them, and property tests show no gain over raw
Python. Six clean runs are also weak evidence: 0 violating runs in 6 is still compatible, at
95% confidence, with up to about 39% of runs having one (and up to 78% for the 2 scored raw
runs). "No violation" means none on eight fixed schedules, not a correct implementation.
raw-1, whose scorer hung, is left unscored and could be a real failure. Separating the arms on
safety would need more adversarial schedules than these eight, and upstream's submissions. The
agents' tests check what the spec states, so catching T1 would need a progress or bounded-work
property in the spec (P5's step bound is not enough, since spinning meets it).

## What differs from upstream's setup

- **Harness:** OpenCode 2.2.1 (`opencode run --format json`) instead of omp. Different
  agent loop, tools, system prompt and context handling.
- **Prompts:** ours. `bundle/TASK.md` plus the arm's section of PLAN.md section 7, the
  same for every run of an arm (`results/prompt-arm-p.md`, `results/prompt-arm-r.md`). Not
  upstream's prompts.
- **Network:** the arm container reaches only opencode.ai, through a host-side proxy
  (tinyproxy, CONNECT 443 to `*.opencode.ai`). Upstream's network setup is not known to
  be the same.
- **Run counts:** Arm P six runs, Arm R three; upstream six per arm.
- **Scoring detail:** the agent's own pytest runs leave `harness/__pycache__` in the
  workspace, which the runner treats as a harness change. For pbt-1, pbt-2, pbt-5, raw-1,
  raw-2 and raw-3 I deleted `__pycache__` folders from the frozen workspace, re-froze and
  re-scored with `python3 -B` (scorer exit 0, `post_score_mutated` false). No source file
  was touched. The gate scorer driver is `results/score.py`.
- **Model access:** the same model name as upstream's DeepSeek Flash is assumed; the
  provider (opencode-go subscription) and its settings are OpenCode's defaults.
