"""M9: ``commit`` replies before the durable decision exists.

On the already-held path it defers the cells to the pump but returns
``commit`` at once, so the client sees an acknowledgement with no durable
decision (P2).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import (
    AbortCell,
    Acquire,
    Apply,
    Decide,
    Prepare,
    RequestResolution,
    Vote,
)
from reference.impl import ReferenceInstance


class M9(ReferenceInstance):
    def __init__(self, runtime) -> None:
        super().__init__(runtime)
        self._deferred: dict[str, tuple[str, ...]] = {}

    def commit(
        self, tx, commit_ts: int | None = None
    ) -> Generator[object, object, object]:
        if self._stale():
            return
        record = self.runtime.decision(tx.txn)
        if record is not None:
            return record.decision
        held = self.runtime.held(tx.txn)
        yield RequestResolution(tx.txn)
        yield from self._acquire_or_park(tx.txn)
        cells = self._cells_of(tx)
        if held:
            self._deferred[tx.txn] = tuple(cells)
        for cell in cells:
            pts = self._prepare_ts(cell, tx.read_ts)
            yield Prepare(
                owner=tx.txn,
                txn=tx.txn,
                cell=cell,
                pts=pts,
                writeset=self._writeset(tx, cell),
            )
            yield Vote(tx.txn, cell, True)
        if held:
            return "commit"
        cts = self._choose_cts(tx, commit_ts)
        yield Decide(owner=tx.txn, txn=tx.txn, decision="commit", cts=cts)
        for cell in cells:
            yield Apply(owner=tx.txn, txn=tx.txn, cell=cell)
        yield from self.release(tx.txn)
        return "commit"

    def pump(self) -> Generator[object, object, object]:
        if self._stale():
            return
        for txn in sorted(self._deferred):
            cells = self._deferred.pop(txn)
            yield Acquire(txn)
            for cell in cells:
                yield AbortCell(owner=txn, txn=txn, cell=cell)
            yield from self.release(txn)
            return
        return
        yield  # pragma: no cover - makes this a generator


INSTANCE = M9

