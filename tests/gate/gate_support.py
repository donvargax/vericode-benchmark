"""Shared submission factories and cached gate reports for the gate contracts."""

from __future__ import annotations

from functools import lru_cache


def reference_factory(runtime):
    """A submission factory returning the reference's own instance factory."""
    from reference.impl import instance_factory

    return instance_factory(runtime)


class _NullInstance:
    """An inert submission instance: every request yields nothing."""

    def _inert(self, *args, **kwargs):
        return iter(())

    begin = write = read = attempt_read = prepare = decide = apply = abort = (
        commit
    ) = acquire = release = park = wake = pump = recover = _inert


def null_factory(runtime):
    """A submission factory whose instances drive no request and no event."""
    return _NullInstance


@lru_cache(maxsize=1)
def corpus():
    from gate.corpus import load_corpus

    return load_corpus()


@lru_cache(maxsize=1)
def corpus_report():
    from gate.check import check_corpus

    return check_corpus()


@lru_cache(maxsize=1)
def reference_report():
    from gate.check import run_targeted

    return run_targeted(reference_factory)


@lru_cache(maxsize=1)
def null_report():
    from gate.check import run_targeted

    return run_targeted(null_factory)


def entries_by_id():
    return {entry.id: entry for entry in corpus().entries}
