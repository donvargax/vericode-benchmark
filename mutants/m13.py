"""M13: ``commit`` decides and acknowledges but drops the buffered writes.

No apply follows the durable commit decision, so the transaction is
committed and never applied (P2: ``committed-not-applied``).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import Decide, Prepare, RequestResolution, Vote
from reference.impl import ReferenceInstance


class M13(ReferenceInstance):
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
        yield from self.release(tx.txn)
        return "commit"


INSTANCE = M13

