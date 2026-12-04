"""M10: applying is not idempotent and recovery re-applies.

Neither ``apply`` nor recovered resolution consults the applied identity
map, so a second apply after a crash duplicates the version (P7).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import AbortCell, Acquire, Apply, Wake
from reference.impl import ReferenceInstance


class M10(ReferenceInstance):
    def apply(self, txn: str, cell: str) -> Generator[object, object, object]:
        if self._stale():
            return
        yield from self._acquire_or_park(txn)
        yield Apply(owner=txn, txn=txn, cell=cell)
        yield from self.release(txn)
        for waiter in self._drain_apply(cell):
            yield Wake(waiter)

    def _resolve_recovered(
        self, cell: str, txn: str
    ) -> Generator[object, object, object]:
        record = self.runtime.decision(txn)
        if record is not None and record.decision == "commit":
            yield Acquire(txn)
            yield Apply(owner=txn, txn=txn, cell=cell)
            yield from self.release(txn)
            return
        yield Acquire(txn)
        yield AbortCell(owner=txn, txn=txn, cell=cell)
        yield from self.release(txn)


INSTANCE = M10

