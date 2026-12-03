"""M11: ``commit`` always records an abort decision.

The vote is yes, yet the durable decision is abort, which is an unlawful
abort (P8).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import Decide, RequestResolution
from reference.impl import ReferenceInstance


class M11(ReferenceInstance):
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
        yield Decide(owner=tx.txn, txn=tx.txn, decision="abort", cts=-1)
        yield from self.release(tx.txn)
        return "abort"


INSTANCE = M11

