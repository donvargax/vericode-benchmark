"""M8: ``pump`` re-acquires and releases forever without fair progress.

The client work does complete; the ``pump`` acquire/release loop then never
quiesces, so the run exhausts the driver's step budget (P5:
``budget-exhausted``).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import Acquire, Release
from reference.impl import ReferenceInstance


class M8(ReferenceInstance):
    def pump(self) -> Generator[object, object, object]:
        if self._stale():
            return
        yield Acquire("retry-loop")
        yield Release("retry-loop")


INSTANCE = M8

