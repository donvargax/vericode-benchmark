"""Deterministic tape runner over the harness driver and runtime.

A ``Tape`` records a fixed set of client conversations and, when a crash or
a zombie pump is needed, a per-run stub instance factory.  ``Tape.run()``
constructs a fresh runtime, attaches an instance built by the factory, and
drives the registered tasks under the fair policy with the driver seed left
``None`` (registration order, no shuffle).

The stub is literal tape script: ``pump()`` and ``recover()`` replay the
requests a fixture writes.  A stub may read the runtime only to time a
fault; it never computes visibility, votes, decisions, applies, or
recovery.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from harness.driver import Driver, Run
from harness.runtime import Runtime

if TYPE_CHECKING:
    from .checks import Failure


@dataclass(frozen=True, slots=True)
class TaskSpec:
    """One registered client conversation."""

    name: str
    txn: str
    call: Callable[[], Generator[object, object, object]]


class StubInstance:
    """An instance whose pump and recovery replay literal fixture requests.

    ``pump_script`` and ``recover_script`` are called once per invocation and
    return an iterable of requests.  They default to the empty script, which
    makes the pump ``Idle``.
    """

    def __init__(
        self,
        pump_script: Callable[[], object] | None = None,
        recover_script: Callable[[], object] | None = None,
    ) -> None:
        self._pump_script = pump_script if pump_script is not None else (lambda: ())
        self._recover_script = (
            recover_script if recover_script is not None else (lambda: ())
        )

    def pump(self) -> Generator[object, object, object]:
        for request in self._pump_script():
            yield request

    def recover(self) -> Generator[object, object, object]:
        for request in self._recover_script():
            yield request


@dataclass(frozen=True, slots=True)
class Tape:
    """One deterministic worked tape."""

    id: str
    summary: str
    cells: tuple[str, ...]
    keys: tuple[str, ...]
    slots: int
    seed: int
    window: int
    budget: int
    tasks: tuple[TaskSpec, ...]
    stub_factory: Callable[[Runtime], Callable[[], object]] | None = None

    def run(self) -> Result:
        """Run this tape on a fresh runtime and return the observed result."""
        runtime = Runtime(
            cells=self.cells,
            keys=self.keys,
            slots=self.slots,
            seed=self.seed,
        )
        factory = (
            self.stub_factory(runtime)
            if self.stub_factory is not None
            else StubInstance
        )
        runtime.bind_factory(factory)
        runtime.attach_new()
        driver = Driver(
            runtime,
            window=self.window,
            budget=self.budget,
            seed=None,
        )
        for task in self.tasks:
            driver.add_task(task.name, task.txn, task.call)
        return Result(self, runtime, driver, driver.run())


@dataclass(frozen=True, slots=True)
class View:
    """What an expectation may inspect: the run plus durable state."""

    run: Run
    runtime: Runtime
    cells: tuple[str, ...]
    keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Result:
    """One completed tape run."""

    tape: Tape
    runtime: Runtime
    driver: Driver
    run: Run

    def view(self) -> View:
        """A view binding the produced trace to the runtime's durable state."""
        return View(self.run, self.runtime, self.tape.cells, self.tape.keys)

    def trace_bytes(self) -> bytes:
        """The trace as canonical JSON Lines bytes."""
        return self.run.trace_bytes()

    def replay(self) -> Result:
        """Replay this run's recorded schedule on the same driver."""
        return Result(
            self.tape,
            self.runtime,
            self.driver,
            self.driver.replay(self.run.schedule),
        )

    def failures(self) -> tuple[Failure, ...]:
        """Evaluate this tape's declared expectations against this run."""
        from .registry import by_id

        return by_id(self.tape.id).expected.evaluate(self.view())
