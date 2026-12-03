"""M3: ``prepare`` acquires per cell but releases only on later iterations.

Each cell is acquired before its prepare, and the release runs only for the
second and later cells (the ``first`` guard skips it on the first iteration).
A one-cell ``prepare`` — the T3 tape — therefore never releases its slot, so
the coordinator's subsequent explicit park holds the slot (P5:
``park-while-holding-slot``).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import Prepare, RequestResolution, Vote
from reference.impl import ReferenceInstance


class M3(ReferenceInstance):
    def prepare(self, tx) -> Generator[object, object, object]:
        if self._stale():
            return
        yield RequestResolution(tx.txn)
        first = True
        for cell in self._cells_of(tx):
            pts = self._prepare_ts(cell, tx.read_ts)
            yield from self._acquire_or_park(tx.txn)
            yield Prepare(
                owner=tx.txn,
                txn=tx.txn,
                cell=cell,
                pts=pts,
                writeset=self._writeset(tx, cell),
            )
            yield Vote(tx.txn, cell, True)
            if not first:
                yield from self.release(tx.txn)
            first = False
        return True


INSTANCE = M3

