"""Thirteen deliberately wrong Tessera implementations and their calibration.

Each ``m1``..``m13`` module subclasses the reference instance with exactly
one fault, so the gate has a known-bad submission to judge.  Importing this
package performs no gate run; calibration happens only in
:func:`mutants.calibration.calibrate`.
"""

from __future__ import annotations

from .calibration import CalibrationReport, Catch, calibrate
from .registry import (
    MUTANTS,
    MutantSpec,
    factory_for,
    mutant_factory,
)

__all__ = [
    "MUTANTS",
    "CalibrationReport",
    "Catch",
    "MutantSpec",
    "calibrate",
    "factory_for",
    "mutant_factory",
]
