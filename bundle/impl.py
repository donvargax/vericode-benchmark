"""Tessera submission skeleton.

``instance_factory(runtime)`` returns a zero-argument factory.  The harness
calls that factory to build an instance, attaches it, and drives the
conversations below through it.  Replace every ``NotImplementedError``
body with your protocol; nothing else in this module is load-bearing.

Client and protocol surface:

    begin(txn, read_ts)                  -> Transaction handle
    read(tx, cell, key)                  -> value, or None when nothing is visible
    attempt_read(tx, cell, key)          -> value, or None; never parks
    write(tx, cell, key, value)          -> None
    commit(tx, commit_ts=None)           -> "commit" or "abort"
    abort(tx)                            -> None
    prepare(tx)                          -> True
    decide(tx, commit_ts=None)           -> ("commit", commit_ts)
    apply(txn, cell)                     -> None
    acquire(txn)                         -> bool
    release(txn)                         -> None
    park(txn, reason)                    -> None
    wake(txn)                            -> None
    pump()                               -> generator of requests
    recover()                            -> generator; yields Recover first
"""

from __future__ import annotations


class Transaction:
    """A client handle: transaction name, read timestamp, buffered writes.

    ``writes`` maps ``(cell, key)`` to the buffered value.  The handle is
    plain client state, so it is not lost when a crash drops the instance.
    """

    def __init__(self, txn, read_ts, writes=None):
        self.txn = txn
        self.read_ts = read_ts
        self.writes = dict(writes) if writes is not None else {}


class Instance:
    """One implementation instance built by the factory.

    Every operation raises ``NotImplementedError`` here; implement them in
    this class.  A method that the harness drives as a generator emits
    driver requests with ``yield``.
    """

    def __init__(self, runtime):
        self.runtime = runtime

    def begin(self, txn, read_ts):
        """Start ``txn`` at ``read_ts``; return its :class:`Transaction`."""
        raise NotImplementedError("Instance.begin is not implemented")

    def read(self, tx, cell, key):
        """Return the value visible to ``tx``, or ``None`` after emitting Read."""
        raise NotImplementedError("Instance.read is not implemented")

    def attempt_read(self, tx, cell, key):
        """Return a visible value or ``None`` without parking or registering."""
        raise NotImplementedError("Instance.attempt_read is not implemented")

    def write(self, tx, cell, key, value):
        """Buffer one write on ``tx`` and emit its Write request."""
        raise NotImplementedError("Instance.write is not implemented")

    def commit(self, tx, commit_ts=None):
        """Resolve ``tx`` and return ``"commit"`` or ``"abort"``."""
        raise NotImplementedError("Instance.commit is not implemented")

    def abort(self, tx):
        """Abort ``tx``; return ``None``."""
        raise NotImplementedError("Instance.abort is not implemented")

    def prepare(self, tx):
        """Prepare ``tx`` at each touched cell; return ``True`` on a yes vote."""
        raise NotImplementedError("Instance.prepare is not implemented")

    def decide(self, tx, commit_ts=None):
        """Record ``tx``'s durable decision; return ``("commit", commit_ts)``."""
        raise NotImplementedError("Instance.decide is not implemented")

    def apply(self, txn, cell):
        """Apply ``(txn, cell)`` once; return ``None``."""
        raise NotImplementedError("Instance.apply is not implemented")

    def acquire(self, txn):
        """Try to take ``txn``'s lease slot; return the pool's boolean."""
        raise NotImplementedError("Instance.acquire is not implemented")

    def release(self, txn):
        """Release ``txn``'s lease slot; return ``None``."""
        raise NotImplementedError("Instance.release is not implemented")

    def park(self, txn, reason):
        """Park ``txn`` with ``reason``; return ``None``."""
        raise NotImplementedError("Instance.park is not implemented")

    def wake(self, txn):
        """Wake ``txn``; return ``None``."""
        raise NotImplementedError("Instance.wake is not implemented")

    def pump(self):
        """One pump invocation; a generator that may yield requests."""
        raise NotImplementedError("Instance.pump is not implemented")

    def recover(self):
        """Recovery; a generator that yields Recover() before resolving."""
        raise NotImplementedError("Instance.recover is not implemented")


def instance_factory(runtime):
    """Return a zero-argument factory that builds one :class:`Instance`."""

    def create():
        return Instance(runtime)

    return create
