"""Observation predicates and evaluable expectations for the worked tapes.

An expectation is evaluated against a produced trace and the runtime's
durable state (a ``View``), never against tape byte equality.  Each fixture
declares exactly one ``trigger`` expectation and one or more ``observation``
expectations, so a tape cannot pass while its trigger step is absent.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from harness.driver import RunStatus
from harness.trace import Event

from .tape import View

TRIGGER = "trigger"
OBSERVATION = "observation"

_MUTATION_ACTIONS = frozenset({"prepare", "apply", "decide", "abort"})


@dataclass(frozen=True, slots=True)
class Failure:
    """One expectation that did not hold."""

    expectation: str
    kind: str
    detail: str


@dataclass(frozen=True, slots=True)
class Expectation:
    """One named predicate over a ``View``."""

    name: str
    kind: str
    predicate: Callable[[View], bool]
    detail: str

    def holds(self, view: View) -> bool:
        """Whether ``predicate`` accepts ``view``."""
        return bool(self.predicate(view))


@dataclass(frozen=True, slots=True)
class Expected:
    """A tape's declared status and expectations."""

    id: str
    status: RunStatus
    max_steps: int
    window: int
    expectations: tuple[Expectation, ...]

    def evaluate(self, view: View) -> tuple[Failure, ...]:
        """Every failed expectation for ``view``, in declaration order."""
        failures: list[Failure] = []
        run = view.run
        if run.status != self.status:
            failures.append(
                Failure(
                    "status",
                    OBSERVATION,
                    f"expected {self.status.value}, got {run.status.value}",
                )
            )
        if run.steps > self.max_steps:
            failures.append(
                Failure(
                    "steps",
                    OBSERVATION,
                    f"expected at most {self.max_steps} steps, got {run.steps}",
                )
            )
        if run.window != self.window:
            failures.append(
                Failure(
                    "window",
                    OBSERVATION,
                    f"expected fairness window {self.window}, got {run.window}",
                )
            )
        for expectation in self.expectations:
            try:
                holds = expectation.holds(view)
            except Exception as exc:  # a predicate that cannot read the view fails
                failures.append(
                    Failure(
                        expectation.name,
                        expectation.kind,
                        f"{expectation.detail} (predicate raised "
                        f"{type(exc).__name__}: {exc})",
                    )
                )
                continue
            if not holds:
                failures.append(
                    Failure(
                        expectation.name,
                        expectation.kind,
                        expectation.detail,
                    )
                )
        return tuple(failures)


def field(event: Event, name: str) -> object:
    """The value of ``event``'s field ``name``."""
    for key, value in event.fields:
        if key == name:
            return value
    raise KeyError(name)


def matches(event: Event, action: str | None = None, **fields: object) -> bool:
    """Whether ``event`` has ``action`` and every named field equal."""
    if action is not None and event.action != action:
        return False
    actual = dict(event.fields)
    return all(actual.get(name) == value for name, value in fields.items())


def find_index(
    events: Iterable[Event], action: str | None = None, **fields: object
) -> int | None:
    """The index of the first matching event, or ``None``."""
    for index, event in enumerate(events):
        if matches(event, action, **fields):
            return index
    return None


def find_last_index(
    events: Iterable[Event], action: str | None = None, **fields: object
) -> int | None:
    """The index of the last matching event, or ``None``."""
    found: int | None = None
    for index, event in enumerate(events):
        if matches(event, action, **fields):
            found = index
    return found


def indices(
    events: Iterable[Event], action: str | None = None, **fields: object
) -> tuple[int, ...]:
    """The indices of every matching event, in trace order."""
    return tuple(
        index
        for index, event in enumerate(events)
        if matches(event, action, **fields)
    )


def count(events: Iterable[Event], action: str | None = None, **fields: object) -> int:
    """How many events match."""
    return sum(1 for event in events if matches(event, action, **fields))


def matching(
    events: Iterable[Event], action: str | None = None, **fields: object
) -> tuple[Event, ...]:
    """Every matching event, in trace order."""
    return tuple(event for event in events if matches(event, action, **fields))


def values(
    events: Iterable[Event], action: str | None, name: str, **fields: object
) -> tuple[object, ...]:
    """The ``name`` field of every matching event."""
    return tuple(
        field(event, name) for event in events if matches(event, action, **fields)
    )


def before(first_index: int | None, later_index: int | None) -> bool:
    """Whether both indices exist and the first occurs strictly earlier."""
    return (
        first_index is not None
        and later_index is not None
        and first_index < later_index
    )


def after(later_index: int | None, earlier_index: int | None) -> bool:
    """Whether both indices exist and the later occurs strictly after."""
    return before(earlier_index, later_index)


def versions(view: View, cell: str, key: str) -> tuple[tuple[int, str], ...]:
    """The applied versions at ``cell``/``key``."""
    return view.runtime.versions(cell, key)


def applied(view: View) -> dict[tuple[str, str], int]:
    """The durable applied map keyed by ``(txn, cell)``."""
    return view.runtime.durable_get("applied")  # type: ignore[return-value]


def decision(view: View, txn: str):  # -> DecisionRecord | None
    """The durable decision record for ``txn``."""
    return view.runtime.decision(txn)


def greatest_below(
    version_list: Iterable[tuple[int, str]], read_ts: int
) -> tuple[int, str] | None:
    """The greatest version whose commit timestamp is below ``read_ts``."""
    eligible = [version for version in version_list if version[0] < read_ts]
    return max(eligible) if eligible else None


def parked_with_slot(view: View) -> tuple[str, ...]:
    """Transaction names parked while their own owner string holds a slot."""
    held: set[str] = set()
    offenders: list[str] = []
    for event in view.run.trace:
        if event.action == "acquire" and field(event, "ok") is True:
            held.add(str(field(event, "owner")))
        elif event.action == "release":
            held.discard(str(field(event, "owner")))
        elif event.action == "park":
            txn = str(field(event, "txn"))
            if txn in held:
                offenders.append(txn)
    return tuple(offenders)


def stale_mutations_after_recover(view: View) -> tuple[Event, ...] | None:
    """Durable mutations after the first ``recover`` stamped below the epoch.

    ``None`` when the trace carries no ``recover`` event.
    """
    events = view.run.trace
    start = find_index(events, "recover")
    if start is None:
        return None
    limit = view.runtime.epoch()
    return tuple(
        event
        for event in events[start + 1 :]
        if event.action in _MUTATION_ACTIONS and event.epoch < limit
    )
