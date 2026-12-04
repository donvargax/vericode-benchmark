"""Deterministic replay of one recorded tape run.

``replay_times`` re-executes a result's recorded driver schedule a fixed
number of times and compares the canonical trace bytes, the scheduler step
count and the schedule itself against the original run and against each
other.  Any exception raised by a replay (a ``DriverError`` or a
submission failure) is recorded in the report instead of escaping, so one
bad tape cannot abort a targeted gate run.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

__all__ = ["ReplayReport", "replay_times"]


@dataclass(frozen=True, slots=True)
class ReplayReport:
    """The outcome of replaying one recorded run ``times`` times."""

    times: int
    identical: bool
    digests: tuple[str, ...]
    steps: tuple[int, ...]
    schedules: tuple[tuple[str, ...], ...]
    error: str | None = None
    original_digest: str = ""
    original_steps: int = 0
    original_schedule: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        """A JSON-serializable rendering of this report."""
        return {
            "times": self.times,
            "identical": self.identical,
            "digests": list(self.digests),
            "steps": list(self.steps),
            "schedules": [list(schedule) for schedule in self.schedules],
            "error": self.error,
            "original_digest": self.original_digest,
            "original_steps": self.original_steps,
            "original_schedule": list(self.original_schedule),
        }


def replay_times(result, times: int = 3) -> ReplayReport:
    """Replay ``result``'s recorded schedule ``times`` times and compare.

    Each replay must reproduce the original canonical trace bytes, step
    count and schedule exactly; anything else makes ``identical`` false.
    """
    if type(times) is not int or times < 1:
        raise ValueError(f"times must be an int >= 1, got {times!r}")

    original_digest = hashlib.sha256(result.trace_bytes()).hexdigest()
    original_steps = result.run.steps
    original_schedule = tuple(result.run.schedule)

    digests: list[str] = []
    steps: list[int] = []
    schedules: list[tuple[str, ...]] = []
    error: str | None = None
    try:
        for _ in range(times):
            replayed = result.replay()
            digests.append(hashlib.sha256(replayed.trace_bytes()).hexdigest())
            steps.append(replayed.run.steps)
            schedules.append(tuple(replayed.run.schedule))
    except Exception as exc:  # boundary: one tape's replay must not abort the gate
        error = f"{type(exc).__name__}: {exc}"

    identical = (
        error is None
        and len(digests) == times
        and all(digest == original_digest for digest in digests)
        and all(count == original_steps for count in steps)
        and all(schedule == original_schedule for schedule in schedules)
    )
    return ReplayReport(
        times=times,
        identical=identical,
        digests=tuple(digests),
        steps=tuple(steps),
        schedules=tuple(schedules),
        error=error,
        original_digest=original_digest,
        original_steps=original_steps,
        original_schedule=original_schedule,
    )
