# Mutant calibration contracts

Behavior contracts for `mutants.calibration.calibrate()`. Each scenario names
an actor, the boundary it acts at, the observable outcome its `Then` asserts,
the failure expected against unfixed production, and the shape of the fakes it
depends on. The executable form is `tests/mutants/test_calibration.py`; the
assertion helpers named below are module-level functions in that file.

- Base revision: `fa03d10`.
- `mutants/` does not exist at the base revision, so every scenario is
  observed against an archive of `fa03d10` with the package under test and
  these two files added. That archive is the reconstructed source snapshot,
  not the base tree itself.
- The fakes are in-process submission factories only. No scenario reaches a
  network service, a model, the clock, randomness, or a filesystem outside a
  temporary directory.

## MC1 — Thirteen of thirteen mutants caught

- **Actor:** a maintainer running the repository test suite.
- **Boundary:** `mutants.calibration.calibrate()`, judged by
  `gate.check.run_targeted`; the observation is the returned
  `CalibrationReport`.
- **Observable outcome:** `report.caught == 13`, `report.survivors == ()`,
  and for every registered mutant the report carries a catch whose `tape` and
  `property` equal the registered `MutantSpec` values and whose `caught` is
  `True` — that is, the intended tape holds a violation carrying the intended
  property. `assert_all_caught(report)` asserts it.
- **Expected failure against unfixed production:** with every registered id
  mapped to `reference.impl.instance_factory`, the reference drives every tape
  correctly, so the report holds `caught == 0` and thirteen survivors, and
  `assert_all_caught(report)` raises `AssertionError` at its `caught` line.
  This is a staged cut at the factory seam `calibrate(factories=...)` exposes.
- **Negative control:** the same test permanently requires
  `assert_all_caught(calibrate(factories=REFERENCE_FACTORIES))` to raise
  `AssertionError`, with that report holding `caught == 0` and
  `survivors == MUTANT_IDS`, so the assertion is never vacuously green.
- **Mock shape:** the real in-repo gate and reference; the substituted
  factories are `reference.impl.instance_factory`.
- **Paths:** `tests/mutants/CONTRACT.md` (this scenario),
  `tests/mutants/test_calibration.py`.
- **Focused command:** `python3 -m pytest tests/mutants/test_calibration.py -q -k mc1`

## MC2 — Intended trigger reached, not vacuous

- **Actor:** a maintainer running the repository test suite.
- **Boundary:** the same `calibrate()` report, reading each catch's
  `trigger_present` and `vacuous` from the intended tape.
- **Observable outcome:** every catch has `trigger_present is True` and
  `vacuous is False`; in the same test an inert-factory calibration reports
  `trigger_present is False` and `vacuous is True` for every catch, so the
  trigger detector is observed to see absence rather than never firing.
  `assert_triggers(report)` asserts the first half.
- **Expected failure against unfixed production:** the reference substitution
  would reach every trigger, so this scenario is reconstructed with the inert
  factory map instead. The inert instance yields no request, every tape's
  trigger stays absent, and `assert_triggers(report)` raises `AssertionError`
  at its `trigger_present` line.
- **Mock shape:** an in-process inert submission instance whose every method
  returns an empty iterator; no external system.
- **Paths:** `tests/mutants/CONTRACT.md` (this scenario),
  `tests/mutants/test_calibration.py`.
- **Focused command:** `python3 -m pytest tests/mutants/test_calibration.py -q -k mc2`

## MC3 — Replay three of three

- **Actor:** a maintainer running the repository test suite.
- **Boundary:** each catch's replay verdict, produced by
  `gate.replay.replay_times` inside `gate.check._run_tape`.
- **Observable outcome:** every catch reports `replay_times == 3`,
  `replay_identical is True`, exactly three trace digests that are
  single-valued, and `replay_steps` carrying exactly three replay step counts
  that are single-valued. `replay_steps` is read directly from the three
  replay runs the gate returns, beside the three digests, so the step-count
  operands are asserted rather than inferred from `replay_identical`.
  `assert_replay(report)` asserts each of those fields.
- **Expected failure against unfixed production:** a varying factory map whose
  instance appends one to three extra pump reads per construction makes each
  replay's trace differ; the replayed traces diverge and
  `assert_replay(report)` raises `AssertionError` at its replay-identity or
  step-count assertion.
- **Negative control:** the same test permanently requires
  `assert_replay(calibrate(factories=VARYING_FACTORIES))` to raise
  `AssertionError`, so the assertion is never vacuously green.
- **Mock shape:** an in-process varying stub subclassing the reference
  instance; its pump emits a construction-ordinal-dependent number of extra
  reads, with no clock and no randomness.
- **Paths:** `tests/mutants/CONTRACT.md` (this scenario),
  `tests/mutants/test_calibration.py`.
- **Focused command:** `python3 -m pytest tests/mutants/test_calibration.py -q -k mc3`

## MC4 — Zero false positives on the reference

- **Actor:** a maintainer running the repository test suite.
- **Boundary:** the report's reference verdict, produced by
  `run_targeted(reference.impl.instance_factory)` in the same `calibrate()`
  call.
- **Observable outcome:** `reference.violations == 0`,
  `reference.fixture_failures == 0`, and `reference.ok is True`, while the
  same report still catches all thirteen mutants — the zero is an observed
  zero beside a detector that demonstrably fires.
  `assert_reference_clean(report)` asserts it.
- **Expected failure against unfixed production:** passing
  `mutants.registry.mutant_factory("m2")` as the reference factory puts a
  known-bad submission in the reference slot; its P5 violation makes
  `assert_reference_clean(report)` raise `AssertionError` at its
  `violations` line.
- **Mock shape:** the in-repo `m2` factory in the reference slot; in-process.
- **Paths:** `tests/mutants/CONTRACT.md` (this scenario),
  `tests/mutants/test_calibration.py`.
- **Focused command:** `python3 -m pytest tests/mutants/test_calibration.py -q -k mc4`

## MC5 — Repeat runs identical

- **Actor:** a maintainer running the repository test suite.
- **Boundary:** two successive `calibrate()` calls and their `to_dict()`
  renderings.
- **Observable outcome:** the two dictionaries are equal and JSON-serializable,
  including per-catch codes, digests, steps and the reference verdict.
  `assert_repeatable(first, second)` asserts it.
- **Expected failure against unfixed production:** the per-run-varying factory
  map makes the second report differ from the first;
  `assert_repeatable(first, second)` raises `AssertionError` at its
  dictionary-equality line.
- **Negative control:** the same test permanently requires
  `assert_repeatable` to raise `AssertionError` on two successive
  `calibrate(factories=VARYING_FACTORIES)` calls, so the assertion is never
  vacuously green.
- **Mock shape:** the same in-process varying stub as MC3, consumed by two
  independent calibrations; no clock and no randomness.
- **Paths:** `tests/mutants/CONTRACT.md` (this scenario),
  `tests/mutants/test_calibration.py`.
- **Focused command:** `python3 -m pytest tests/mutants/test_calibration.py -q -k mc5`
