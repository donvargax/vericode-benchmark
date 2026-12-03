"""M1: reads answer from a version snapshot taken once at ``begin``.

The snapshot is never refreshed, so a later committed version at the cell is
invisible and ``read`` can emit ``ReadOk`` with a stale version (P3).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import Read, ReadOk
from reference.impl import ReferenceInstance


class M1(ReferenceInstance):
    def begin(self, txn: str, read_ts: int) -> Generator[object, object, object]:
        tx = yield from super().begin(txn, read_ts)
        # The runtime exposes no public cell/key enumeration; a rename should
        # fail here rather than silently snapshot nothing.
        cells = self.runtime._cells
        keys = self.runtime._keys
        tx.snapshot = {
            cell: {key: tuple(self.runtime.versions(cell, key)) for key in keys}
            for cell in cells
        }
        return tx

    def read(
        self, tx, cell: str, key: str
    ) -> Generator[object, object, object]:
        while True:
            if self._barrier(cell, key, tx.read_ts):
                yield Read(tx.txn, cell, key)
                return None
            versions = tx.snapshot.get(cell, {}).get(key, ())
            eligible = [version for version in versions if version[0] < tx.read_ts]
            if eligible:
                value = max(eligible)[1]
                yield ReadOk(tx.txn, cell, key, value)
                return value
            yield Read(tx.txn, cell, key)
            return None


INSTANCE = M1

