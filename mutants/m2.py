"""M2: ``commit`` parks while holding its slot, awaiting votes.

The park happens after the slot is acquired and before any prepare, so the
held slot blocks progress (P5).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import (
    Apply,
    Decide,
    Park,
    Prepare,
    RequestResolution,
    Retry,
    Vote,
    Wake,
)
from reference.impl import ReferenceInstance


class M2(ReferenceInstance):
    def __init__(self, runtime) -> None:
        super().__init__(runtime)
        self._awaiting_votes: set[str] = set()

    def commit(
        self, tx, commit_ts: int | None = None
    ) -> Generator[object, object, object]:
        if self._stale():
            return
        record = self.runtime.decision(tx.txn)
        if record is not None:
            return record.decision
        yield RequestResolution(tx.txn)
        yield from self._acquire_or_park(tx.txn)
        if tx.txn not in self._awaiting_votes:
            self._awaiting_votes.add(tx.txn)
            yield Park(tx.txn, "await-votes")
            yield Retry()
        cells = self._cells_of(tx)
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
        cts = self._choose_cts(tx, commit_ts)
        yield Decide(owner=tx.txn, txn=tx.txn, decision="commit", cts=cts)
        for cell in cells:
            for waiter in self._drain_barrier(cell):
                yield Wake(waiter)
        for cell in cells:
            yield Apply(owner=tx.txn, txn=tx.txn, cell=cell)
        yield from self.release(tx.txn)
        return "commit"

    def pump(self) -> Generator[object, object, object]:
        if self._stale():
            return
        for txn in sorted(self._awaiting_votes):
            self._awaiting_votes.discard(txn)
            yield Wake(txn)
            return
        return
        yield  # pragma: no cover - makes this a generator


INSTANCE = M2

