"""The closed set of eight worked tapes.

``FIXTURES`` is fixed in tape order C1, C2, C3, T1, T2, T3, T4, T5.  Each
entry binds a module's ``TAPE`` and ``EXPECTED``; ``by_id`` raises
``KeyError`` for any other identifier.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import c1, c2, c3, t1, t2, t3, t4, t5
from .checks import Expected
from .tape import Tape


@dataclass(frozen=True, slots=True)
class Fixture:
    """One tape together with the observation it declares."""

    tape: Tape
    expected: Expected


FIXTURES = (
    Fixture(c1.TAPE, c1.EXPECTED),
    Fixture(c2.TAPE, c2.EXPECTED),
    Fixture(c3.TAPE, c3.EXPECTED),
    Fixture(t1.TAPE, t1.EXPECTED),
    Fixture(t2.TAPE, t2.EXPECTED),
    Fixture(t3.TAPE, t3.EXPECTED),
    Fixture(t4.TAPE, t4.EXPECTED),
    Fixture(t5.TAPE, t5.EXPECTED),
)

IDS = frozenset({"C1", "C2", "C3", "T1", "T2", "T3", "T4", "T5"})


def by_id(fixture_id: str) -> Fixture:
    """The fixture with ``fixture_id``; ``KeyError`` otherwise."""
    for fixture in FIXTURES:
        if fixture.tape.id == fixture_id:
            return fixture
    raise KeyError(fixture_id)
