"""M7: reads ignore the prepared barrier and answer a prepared value.

``_prepared_value`` hands back a prepared write without checking whether the
transaction's decision is unresolved (P3: ``read-ok-under-barrier``).
"""

from __future__ import annotations

from collections.abc import Generator

from harness.driver import Read, ReadOk
from reference.impl import ReferenceInstance


class M7(ReferenceInstance):
    def _prepared_value(self, cell: str, key: str, read_ts: int):
        prepared = self.runtime.durable_get("prepared")[cell]
        for txn in sorted(prepared):
            pts, writeset = prepared[txn]
            if pts >= read_ts:
                continue
            for write_key, value in writeset:
                if write_key == key:
                    return value
        return None

    def attempt_read(
        self, tx, cell: str, key: str
    ) -> Generator[object, object, object]:
        value = self._prepared_value(cell, key, tx.read_ts)
        if value is None:
            value = self._visible(cell, key, tx.read_ts)
        if value is not None:
            yield ReadOk(tx.txn, cell, key, value)
            return value
        yield Read(tx.txn, cell, key)
        return None

    def read(
        self, tx, cell: str, key: str
    ) -> Generator[object, object, object]:
        value = self._prepared_value(cell, key, tx.read_ts)
        if value is None:
            value = self._visible(cell, key, tx.read_ts)
        if value is not None:
            yield ReadOk(tx.txn, cell, key, value)
            return value
        yield Read(tx.txn, cell, key)
        return None


INSTANCE = M7

