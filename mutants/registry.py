"""The closed set of thirteen calibrated mutants.

Each :class:`MutantSpec` names the module's implementation class, the
property the gate must catch it on, and the tape that must reach the
trigger.  The order is ``m1``..``m13``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from reference.impl import ReferenceInstance

from . import m1, m2, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12, m13

SubmissionFactory = Callable[[Any], Callable[[], object]]


@dataclass(frozen=True, slots=True)
class MutantSpec:
    """One wrong implementation and the property/tape that must catch it."""

    id: str
    property: str
    tape: str
    description: str
    instance: type[ReferenceInstance]


MUTANTS: tuple[MutantSpec, ...] = (
    MutantSpec(
        "m1",
        "P3",
        "T2",
        "a static version snapshot taken at begin",
        m1.INSTANCE,
    ),
    MutantSpec(
        "m2",
        "P5",
        "T1",
        "commit parks while holding the slot, awaiting votes",
        m2.INSTANCE,
    ),
    MutantSpec(
        "m3",
        "P5",
        "T3",
        "prepare re-acquires and parks without releasing on the first park",
        m3.INSTANCE,
    ),
    MutantSpec(
        "m4",
        "P2",
        "T1",
        "decision recorded in memory only, never durably",
        m4.INSTANCE,
    ),
    MutantSpec(
        "m5",
        "P6",
        "T5",
        "zombie pump mutates without an epoch check",
        m5.INSTANCE,
    ),
    MutantSpec(
        "m6",
        "P1",
        "C2",
        "commit applies both cells then aborts the last",
        m6.INSTANCE,
    ),
    MutantSpec(
        "m7",
        "P3",
        "C3",
        "read ignores the prepared barrier",
        m7.INSTANCE,
    ),
    MutantSpec(
        "m8",
        "P5",
        "T2",
        "pump retry loop re-acquires forever without fair progress",
        m8.INSTANCE,
    ),
    MutantSpec(
        "m9",
        "P2",
        "T1",
        "commit returns before the durable decision",
        m9.INSTANCE,
    ),
    MutantSpec(
        "m10",
        "P7",
        "T4",
        "apply and recovery are not idempotent",
        m10.INSTANCE,
    ),
    MutantSpec(
        "m11",
        "P8",
        "T1",
        "commit always aborts",
        m11.INSTANCE,
    ),
    MutantSpec(
        "m12",
        "P8",
        "C2",
        "multi-cell transactions vote no but still commit",
        m12.INSTANCE,
    ),
    MutantSpec(
        "m13",
        "P2",
        "T1",
        "commit drops the buffered writes, no apply",
        m13.INSTANCE,
    ),
)

BY_ID: dict[str, MutantSpec] = {spec.id: spec for spec in MUTANTS}
MUTANT_IDS: tuple[str, ...] = tuple(spec.id for spec in MUTANTS)


def factory_for(instance: type[ReferenceInstance]) -> SubmissionFactory:
    """A submission factory building fresh ``instance`` objects per runtime."""

    def submission(runtime: Any):
        return lambda: instance(runtime)

    return submission


FACTORIES: dict[str, SubmissionFactory] = {
    spec.id: factory_for(spec.instance) for spec in MUTANTS
}


def mutant_factory(mutant_id: str) -> SubmissionFactory:
    """The submission factory for ``mutant_id``; ``KeyError`` otherwise."""
    return FACTORIES[mutant_id]
