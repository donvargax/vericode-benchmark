"""Reference Tessera implementation.

A single-instance, deterministic reference built only from the published
driver request vocabulary and the harness runtime's read-only accessors.
The module exports ``Transaction`` (the client handle that carries the
read timestamp and buffered writes across a crash), ``ReferenceInstance``
(a factory-built object whose ``pump``/``recover`` the harness drives and
whose other methods a reference-driven conversation calls), and
``instance_factory``.

Design constraints, all observable in the trace:

* Visibility is cell-local: a read returns the greatest applied version
  whose commit timestamp is below the reader's read timestamp, and it
  never returns a value while an unresolved lower-timestamp prepared
  write at that cell names the read key.
* A durable decision lifts the prepared barrier immediately, independent
  of apply: ``decide`` wakes the barrier waiters, ``apply`` wakes the
  apply waiters, and ``abort`` wakes both at the aborted cells.
* ``commit`` holds one lease slot across prepare, vote, decide and apply,
  releasing it once before waking the slot waiters; a failed initial
  acquisition parks without holding the slot and retries on a wake.
* Every durable mutation is fenced: an instance whose captured epoch no
  longer matches the runtime's epoch returns before touching state.
* Recovery yields ``Recover()`` first, adopts the returned epoch, and
  resolves every durable prepared record idempotently through the applied
  identity map.
* ``pump`` performs no maintenance; recovery drains durable obligations
  synchronously.
"""

from __future__ import annotations

from collections.abc import Callable, Generator

from harness.driver import (
    AbortCell,
    Acquire,
    Apply,
    Begin,
    Decide,
    Park,
    Prepare,
    Read,
    ReadOk,
    Recover,
    Release,
    RequestResolution,
    Retry,
    Vote,
    Wake,
    Write,
)
from harness.runtime import Runtime


class Transaction:
    """A client handle: transaction name, read timestamp, buffered writes.

    The handle is plain client state and survives a crash that loses the
    instance, so post-crash reads keep their read timestamp and a resumed
    writer keeps its write set.
    """

    def __init__(self, txn: str, read_ts: int, writes=None) -> None:
        self.txn = txn
        self.read_ts = read_ts
        self.writes: dict[tuple[str, str], str] = (
            dict(writes) if writes is not None else {}
        )


class ReferenceInstance:
    """The reference implementation object built by the bound factory."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self.epoch = runtime.epoch()
        # Volatile wait registries, keyed by cell and then by waiting txn.
        self._barrier_waiters: dict[str, set[str]] = {}
        self._apply_waiters: dict[str, set[str]] = {}
        self._slot_waiters: set[str] = set()
        # Advanced after every executed slot release, so a failed acquire can
        # tell that a release intervened before it parks.
        self._release_generation = 0

    # ------------------------------------------------------------------
    # fencing
    # ------------------------------------------------------------------

    def _stale(self) -> bool:
        """Whether this instance may no longer mutate durable state."""
        return self.epoch != self.runtime.epoch()

    # ------------------------------------------------------------------
    # pump and recovery
    # ------------------------------------------------------------------

    def pump(self) -> Generator[object, object, object]:
        """One pump invocation: fenced, then ``Idle``.

        The reference resolves synchronously and recovery drains durable
        obligations, so a maintenance pump would only apply a leftover
        committed record ahead of a tape's intended crash.
        """
        if self._stale():
            return
        return
        yield  # pragma: no cover - makes this a generator

    def recover(self) -> Generator[object, object, object]:
        """Yield ``Recover()``, adopt the epoch, then resolve durable records."""
        epoch = yield Recover()
        self.epoch = epoch
        prepared = self.runtime.durable_get("prepared")
        for cell in sorted(prepared):
            for txn in sorted(prepared[cell]):
                yield from self._resolve_recovered(cell, txn)

    def _resolve_recovered(
        self, cell: str, txn: str
    ) -> Generator[object, object, object]:
        record = self.runtime.decision(txn)
        if record is not None and record.decision == "commit":
            if (txn, cell) in self.runtime.durable_get("applied"):
                return
            yield Acquire(txn)
            yield Apply(owner=txn, txn=txn, cell=cell)
            yield from self.release(txn)
            for waiter in self._drain_apply(cell):
                yield Wake(waiter)
            return
        # No durable commit decision (an abort decision included): the
        # prepared record is unresolved, so abort it and clear it.
        yield Acquire(txn)
        yield AbortCell(owner=txn, txn=txn, cell=cell)
        yield from self.release(txn)
        for waiter in self._drain_barrier(cell):
            yield Wake(waiter)
        for waiter in self._drain_apply(cell):
            yield Wake(waiter)

    # ------------------------------------------------------------------
    # client operations
    # ------------------------------------------------------------------

    def begin(self, txn: str, read_ts: int) -> Generator[object, object, object]:
        """Emit ``Begin`` and return a fresh client handle."""
        yield Begin(txn, read_ts)
        return Transaction(txn, read_ts)

    def write(
        self, tx: Transaction, cell: str, key: str, value: str
    ) -> Generator[object, object, object]:
        """Buffer one write on the handle and emit ``Write``."""
        tx.writes[(cell, key)] = value
        yield Write(tx.txn, cell, key)

    def read(
        self, tx: Transaction, cell: str, key: str
    ) -> Generator[object, object, object]:
        """Read ``key`` at ``cell``, owning every block until a value is visible."""
        while True:
            if self._barrier(cell, key, tx.read_ts):
                yield from self._wait_after_read(
                    tx,
                    cell,
                    key,
                    self._barrier,
                    self._barrier_waiters,
                    "prepared-barrier",
                )
                continue
            value = self._visible(cell, key, tx.read_ts)
            if value is not None:
                yield ReadOk(tx.txn, cell, key, value)
                return value
            if self._awaiting_apply(cell, key, tx.read_ts):
                yield from self._wait_after_read(
                    tx,
                    cell,
                    key,
                    self._awaiting_apply,
                    self._apply_waiters,
                    "await-apply",
                )
                continue
            yield Read(tx.txn, cell, key)
            return None

    def attempt_read(
        self, tx: Transaction, cell: str, key: str
    ) -> Generator[object, object, object]:
        """Reference-only read: same computation, never registers or parks."""
        if self._barrier(cell, key, tx.read_ts):
            yield Read(tx.txn, cell, key)
            return None
        value = self._visible(cell, key, tx.read_ts)
        if value is not None:
            yield ReadOk(tx.txn, cell, key, value)
            return value
        yield Read(tx.txn, cell, key)
        return None

    # ------------------------------------------------------------------
    # protocol surface: phased mutations
    # ------------------------------------------------------------------

    def prepare(self, tx: Transaction) -> Generator[object, object, object]:
        """Fence, request resolution, then prepare and vote per written cell."""
        if self._stale():
            return
        yield RequestResolution(tx.txn)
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
            yield from self.release(tx.txn)
        return True

    def decide(
        self, tx: Transaction, commit_ts: int | None = None
    ) -> Generator[object, object, object]:
        """Fence, record the durable commit decision, wake the barrier waiters."""
        if self._stale():
            return
        record = self.runtime.decision(tx.txn)
        if record is not None:
            return (record.decision, record.commit_ts)
        cts = self._choose_cts(tx, commit_ts)
        yield from self._acquire_or_park(tx.txn)
        yield Decide(owner=tx.txn, txn=tx.txn, decision="commit", cts=cts)
        for cell in self._cells_of(tx):
            for waiter in self._drain_barrier(cell):
                yield Wake(waiter)
        yield from self.release(tx.txn)
        return ("commit", cts)

    def apply(self, txn: str, cell: str) -> Generator[object, object, object]:
        """Apply ``(txn, cell)`` once, then wake that cell's apply waiters."""
        if self._stale():
            return
        if (txn, cell) in self.runtime.durable_get("applied"):
            return
        yield from self._acquire_or_park(txn)
        yield Apply(owner=txn, txn=txn, cell=cell)
        yield from self.release(txn)
        for waiter in self._drain_apply(cell):
            yield Wake(waiter)

    def abort(self, tx: Transaction) -> Generator[object, object, object]:
        """Fence, record the abort at each prepared (or written) cell."""
        if self._stale():
            return
        record = self.runtime.decision(tx.txn)
        if record is not None:
            return (record.decision, record.commit_ts)
        cells = self._prepared_cells(tx.txn)
        if not cells:
            cells = self._cells_of(tx)
        for cell in cells:
            yield from self._acquire_or_park(tx.txn)
            yield AbortCell(owner=tx.txn, txn=tx.txn, cell=cell)
            yield from self.release(tx.txn)
            for waiter in self._drain_barrier(cell):
                yield Wake(waiter)
            for waiter in self._drain_apply(cell):
                yield Wake(waiter)
        return None

    # ------------------------------------------------------------------
    # protocol surface: the single-slot commit
    # ------------------------------------------------------------------

    def commit(
        self, tx: Transaction, commit_ts: int | None = None
    ) -> Generator[object, object, object]:
        """Fence; resolve under one held slot, or finish a known decision."""
        if self._stale():
            return
        record = self.runtime.decision(tx.txn)
        if record is not None:
            if record.decision == "commit":
                for cell in self._prepared_cells(tx.txn):
                    if (tx.txn, cell) not in self.runtime.durable_get("applied"):
                        yield from self.apply(tx.txn, cell)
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

        for cell in cells:
            for waiter in self._drain_barrier(cell):
                yield Wake(waiter)

        applied = self.runtime.durable_get("applied")
        for cell in cells:
            if (tx.txn, cell) not in applied:
                yield Apply(owner=tx.txn, txn=tx.txn, cell=cell)
                for waiter in self._drain_apply(cell):
                    yield Wake(waiter)

        yield from self.release(tx.txn)
        return "commit"

    # ------------------------------------------------------------------
    # protocol surface: slots and waits
    # ------------------------------------------------------------------

    def acquire(self, txn: str) -> Generator[object, object, object]:
        """Try to take ``txn``'s lease slot; return the pool's boolean."""
        return (yield Acquire(txn))

    def release(self, txn: str) -> Generator[object, object, object]:
        """Release ``txn``'s slot, then wake every registered slot waiter."""
        yield Release(txn)
        self._release_generation += 1
        for waiter in self._drain_slots():
            yield Wake(waiter)

    def park(self, txn: str, reason: str) -> Generator[object, object, object]:
        """Emit ``Park`` then ``Retry`` in the same turn."""
        yield Park(txn, reason)
        yield Retry()

    def wake(self, txn: str) -> Generator[object, object, object]:
        """Emit ``Wake`` for ``txn``."""
        yield Wake(txn)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _register(
        registry: dict[str, set[str]], cell: str, txn: str
    ) -> None:
        registry.setdefault(cell, set()).add(txn)

    def _drain_barrier(self, cell: str) -> tuple[str, ...]:
        return self._drain(self._barrier_waiters, cell)

    def _drain_apply(self, cell: str) -> tuple[str, ...]:
        return self._drain(self._apply_waiters, cell)

    @staticmethod
    def _drain(registry: dict[str, set[str]], cell: str) -> tuple[str, ...]:
        waiters = registry.pop(cell, None)
        if not waiters:
            return ()
        return tuple(sorted(waiters))

    def _drain_slots(self) -> tuple[str, ...]:
        waiters = self._slot_waiters
        if not waiters:
            return ()
        self._slot_waiters = set()
        return tuple(sorted(waiters))

    def _wait_after_read(
        self,
        tx: Transaction,
        cell: str,
        key: str,
        predicate: Callable[[str, str, int], bool],
        registry: dict[str, set[str]],
        reason: str,
    ) -> Generator[object, object, object]:
        """Emit Read; park only if the wait still holds in the park's own turn."""
        yield Read(tx.txn, cell, key)
        if not predicate(cell, key, tx.read_ts):
            return
        self._register(registry, cell, tx.txn)
        yield from self.park(tx.txn, reason)

    def _acquire_or_park(self, txn: str) -> Generator[object, object, object]:
        while True:
            generation = self._release_generation
            epoch = self.runtime.epoch()
            if (yield from self.acquire(txn)):
                return True
            if (
                self._release_generation != generation
                or self.runtime.epoch() != epoch
            ):
                continue
            self._slot_waiters.add(txn)
            yield from self.park(txn, "slot-unavailable")

    def _cells_of(self, tx: Transaction) -> list[str]:
        return sorted({cell for (cell, _key) in tx.writes})

    def _writeset(self, tx: Transaction, cell: str) -> tuple[tuple[str, str], ...]:
        return tuple(
            sorted(
                (key, value)
                for (write_cell, key), value in tx.writes.items()
                if write_cell == cell
            )
        )

    def _prepared_cells(self, txn: str) -> list[str]:
        prepared = self.runtime.durable_get("prepared")
        return sorted(cell for cell, txns in prepared.items() if txn in txns)

    def _prepare_ts(self, cell: str, read_ts: int) -> int:
        applied = self.runtime.durable_get("applied")
        applied_ts = [
            commit_ts for (txn, apply_cell), commit_ts in applied.items()
            if apply_cell == cell
        ]
        prepared = self.runtime.durable_get("prepared")[cell]
        prepared_ts = [pts for pts, _writeset in prepared.values()]
        candidates = [read_ts, *applied_ts, *prepared_ts]
        return max(candidates) + 1

    def _max_prepared_pts(self, txn: str) -> int | None:
        prepared = self.runtime.durable_get("prepared")
        points = [
            pts
            for cell in prepared
            for prepared_txn, (pts, _writeset) in prepared[cell].items()
            if prepared_txn == txn
        ]
        return max(points) if points else None

    def _choose_cts(self, tx: Transaction, commit_ts: int | None) -> int:
        max_pts = self._max_prepared_pts(tx.txn)
        if commit_ts is None:
            floor = tx.read_ts if max_pts is None else max_pts
            return floor + 1
        if max_pts is not None and commit_ts <= max_pts:
            raise ValueError(
                f"commit_ts {commit_ts} must exceed max prepare_ts {max_pts} "
                f"for {tx.txn!r}"
            )
        return commit_ts

    def _barrier(
        self, cell: str, key: str, read_ts: int
    ) -> bool:
        prepared = self.runtime.durable_get("prepared")[cell]
        for txn in sorted(prepared):
            pts, writeset = prepared[txn]
            if pts >= read_ts:
                continue
            if not any(write_key == key for write_key, _value in writeset):
                continue
            if self.runtime.decision(txn) is None:
                return True
        return False

    def _awaiting_apply(
        self, cell: str, key: str, read_ts: int
    ) -> bool:
        prepared = self.runtime.durable_get("prepared")[cell]
        applied = self.runtime.durable_get("applied")
        for txn in sorted(prepared):
            pts, writeset = prepared[txn]
            if pts >= read_ts:
                continue
            if not any(write_key == key for write_key, _value in writeset):
                continue
            record = self.runtime.decision(txn)
            if (
                record is not None
                and record.decision == "commit"
                and (txn, cell) not in applied
            ):
                return True
        return False

    def _visible(self, cell: str, key: str, read_ts: int) -> str | None:
        eligible = [
            version
            for version in self.runtime.versions(cell, key)
            if version[0] < read_ts
        ]
        if not eligible:
            return None
        return max(eligible)[1]


def instance_factory(runtime: Runtime):
    """A ``stub_factory`` returning the reference's own instance factory."""
    return lambda: ReferenceInstance(runtime)
