"""Worked Tessera tapes: executable fixtures and their declared observations.

A fixture is a recorded driver tape, not an implementation adapter.  Each
module exports ``TAPE`` and ``EXPECTED``; ``fixtures.registry`` collects the
closed set of eight tapes.  Consumers that run their own implementation
evaluate ``EXPECTED`` against their own trace and durable state.
"""
