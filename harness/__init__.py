"""Tessera harness: the deterministic runtime and trace.

``harness.trace`` defines the immutable event model and the canonical JSON
Lines codec for a Tessera trace.  ``harness.runtime`` implements the
step/event runtime: the slot pool, durable epoch and stores, prepared,
decision and version records with copies on read, and the crash/recover
attached-and-detached instance model.  ``harness.driver`` implements the
fair cooperative driver over generator-based client conversations,
including park/wake, run status, crash recovery and recorded-schedule
replay.

Consumers: S1 (``spec/``, ``fixtures/``), R1 (``reference/impl.py``), B1
(bundle), G1 (``gate/``), P1 (``runner/``).
"""
