"""M5: a stale instance's pump mutates without an epoch fence.

``pump`` deliberately skips the staleness check and emits an abort decision
for a synthetic owner once, which is a stale-epoch mutation (P6).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import Acquire, Decide, Release
from reference.impl import ReferenceInstance


class M5(ReferenceInstance):
    def __init__(self, runtime) -> None:
        super().__init__(runtime)
        self._fired = False

    def pump(self) -> Generator[object, object, object]:
        if not self._stale() or self._fired:
            return
        self._fired = True
        yield Acquire("zombie-pump")
        yield Decide(
            owner="zombie-pump", txn="zombie-pump", decision="abort", cts=0
        )
        yield Release("zombie-pump")


INSTANCE = M5

