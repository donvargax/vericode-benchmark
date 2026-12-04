"""M12: a multi-cell transaction votes no but still commits.

Every cell of a multi-cell transaction is prepared with a ``False`` vote and
the transaction then records a commit decision (P8: ``unlawful-no-vote``).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import Apply, Decide, Prepare, RequestResolution, Vote
from reference.impl import ReferenceInstance


class M12(ReferenceInstance):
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
        multi = len(cells) > 1
        for cell in cells:
            pts = self._prepare_ts(cell, tx.read_ts)
            yield Prepare(
                owner=tx.txn,
                txn=tx.txn,
                cell=cell,
                pts=pts,
                writeset=self._writeset(tx, cell),
            )
            yield Vote(tx.txn, cell, not multi)
        cts = self._choose_cts(tx, commit_ts)
        yield Decide(owner=tx.txn, txn=tx.txn, decision="commit", cts=cts)
        for cell in cells:
            yield Apply(owner=tx.txn, txn=tx.txn, cell=cell)
        yield from self.release(tx.txn)
        return "commit"


INSTANCE = M12

