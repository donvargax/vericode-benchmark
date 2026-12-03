"""Calibrate the thirteen mutants against the targeted gate.

Each mutant is submitted to :func:`gate.check.run_targeted`; on its intended
tape the mutant is caught only when a violation carries the intended
property.  Fixture failures are not the catch predicate: some mutants fail
no frozen expectation, and some complete with a deadlock status, while the
property they were built to violate is still observed.

The reference is calibrated in the same call, so a zero violation count is
an observed zero rather than a detector that never fires.  No gate run
happens at import time.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from gate.check import run_targeted
from reference.impl import instance_factory as reference_instance_factory

from . import registry

__all__ = [
    "CalibrationReport",
    "Catch",
    "ReferenceVerdict",
    "calibrate",
]

SubmissionFactory = registry.SubmissionFactory


@dataclass(frozen=True, slots=True)
class Catch:
    """One mutant's intended-tape verdict."""

    mutant: str
    property: str
    tape: str
    caught: bool
    trigger_present: bool
    vacuous: bool
    codes: tuple[str, ...]
    replay_identical: bool
    replay_times: int
    replay_steps: tuple[int, ...]
    status: str
    steps: int
    digests: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReferenceVerdict:
    """The reference's aggregate verdict, summed over every tape."""

    ok: bool
    violations: int
    fixture_failures: int


@dataclass(frozen=True, slots=True)
class CalibrationReport:
    """The mutant catches and the reference control from one calibration."""

    catches: tuple[Catch, ...]
    reference: ReferenceVerdict
    replay_times: int

    @property
    def caught(self) -> int:
        return sum(1 for catch in self.catches if catch.caught)

    @property
    def survivors(self) -> tuple[str, ...]:
        return tuple(catch.mutant for catch in self.catches if not catch.caught)

    @property
    def trigger_covered(self) -> bool:
        return bool(self.catches) and all(
            catch.trigger_present and not catch.vacuous for catch in self.catches
        )

    @property
    def replay_stable(self) -> bool:
        return bool(self.catches) and all(
            catch.replay_identical
            and catch.replay_times == self.replay_times
            and len(catch.digests) == self.replay_times
            and len(set(catch.digests)) == 1
            and len(catch.replay_steps) == self.replay_times
            and len(set(catch.replay_steps)) == 1
            for catch in self.catches
        )

    @property
    def ok(self) -> bool:
        return (
            bool(self.catches)
            and not self.survivors
            and self.trigger_covered
            and self.replay_stable
            and self.reference.ok
        )

    def to_dict(self) -> dict[str, object]:
        """A JSON-serializable, byte-stable rendering of this report."""
        return {
            "catches": [
                {
                    "mutant": catch.mutant,
                    "property": catch.property,
                    "tape": catch.tape,
                    "caught": catch.caught,
                    "trigger_present": catch.trigger_present,
                    "vacuous": catch.vacuous,
                    "codes": list(catch.codes),
                    "replay_identical": catch.replay_identical,
                    "replay_times": catch.replay_times,
                    "replay_steps": list(catch.replay_steps),
                    "status": catch.status,
                    "steps": catch.steps,
                    "digests": list(catch.digests),
                }
                for catch in self.catches
            ],
            "reference": {
                "ok": self.reference.ok,
                "violations": self.reference.violations,
                "fixture_failures": self.reference.fixture_failures,
            },
            "replay_times": self.replay_times,
            "caught": self.caught,
            "survivors": list(self.survivors),
            "trigger_covered": self.trigger_covered,
            "replay_stable": self.replay_stable,
            "ok": self.ok,
        }


def calibrate(
    factories: Mapping[str, SubmissionFactory] | None = None,
    replay_times: int = 3,
    reference_factory: SubmissionFactory | None = None,
) -> CalibrationReport:
    """Run every registered mutant and the reference through the gate.

    ``factories`` defaults to :data:`mutants.registry.FACTORIES` and
    ``reference_factory`` to :func:`reference.impl.instance_factory`.  The
    factory maps are the seam calibration's callers substitute through.
    """
    submissions = registry.FACTORIES if factories is None else factories
    reference_submission = (
        reference_instance_factory
        if reference_factory is None
        else reference_factory
    )

    catches: list[Catch] = []
    for spec in registry.MUTANTS:
        report = run_targeted(submissions[spec.id], replay_times)
        tape = report.tape(spec.tape)
        replay = tape.replay
        catches.append(
            Catch(
                mutant=spec.id,
                property=spec.property,
                tape=spec.tape,
                caught=any(
                    violation.property == spec.property
                    for violation in tape.violations
                ),
                trigger_present=tape.trigger_present,
                vacuous=tape.vacuous,
                codes=tuple(sorted({violation.code for violation in tape.violations})),
                replay_identical=replay is not None and replay.identical,
                replay_times=0 if replay is None else replay.times,
                replay_steps=() if replay is None else tuple(replay.steps),
                status=tape.status,
                steps=tape.steps,
                digests=() if replay is None else tuple(replay.digests),
            )
        )

    reference_report = run_targeted(reference_submission, replay_times)
    reference = ReferenceVerdict(
        ok=reference_report.ok,
        violations=sum(
            len(tape.violations) for tape in reference_report.tapes
        ),
        fixture_failures=sum(
            len(tape.fixture_failures) for tape in reference_report.tapes
        ),
    )
    return CalibrationReport(
        catches=tuple(catches),
        reference=reference,
        replay_times=replay_times,
    )
