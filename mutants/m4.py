"""M4: a commit decision is recorded in memory only, never durably.

On the already-held path ``commit`` votes and answers ``commit`` without
emitting ``Decide``, so the acknowledgement has no durable record (P2).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import Apply, Decide, Prepare, RequestResolution, Vote
from reference.impl import ReferenceInstance


class M4(ReferenceInstance):
    def __init__(self, runtime) -> None:
        super().__init__(runtime)
        self._memory: dict[str, str] = {}

    def commit(
        self, tx, commit_ts: int | None = None
    ) -> Generator[object, object, object]:
        if self._stale():
            return
        held = self.runtime.held(tx.txn)
        yield RequestResolution(tx.txn)
        yield from self._acquire_or_park(tx.txn)
        if held:
            for cell in self._cells_of(tx):
                pts = self._prepare_ts(cell, tx.read_ts)
                yield Prepare(
                    owner=tx.txn,
                    txn=tx.txn,
                    cell=cell,
                    pts=pts,
                    writeset=self._writeset(tx, cell),
                )
                yield Vote(tx.txn, cell, True)
            self._memory[tx.txn] = "commit"
            yield from self.release(tx.txn)
            return "commit"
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
            yield Apply(owner=tx.txn, txn=tx.txn, cell=cell)
        yield from self.release(tx.txn)
        return "commit"


INSTANCE = M4

