"""P5: a resolution-requested transaction reaches a decision and never waits
while holding the lease slot it needs to make progress."""

from harness.driver import RunStatus

from . import public_harness


def test_p5_bounded_resolution():
    def holder(scene):
        instance = scene.instance
        tx = yield from instance.begin("H", 1)
        yield from instance.acquire("H")
        yield from instance.write(tx, "c0", "k", "h")
        yield from instance.commit(tx, commit_ts=3)

    def contender(scene):
        instance = scene.instance
        tx = yield from instance.begin("C", 1)
        yield from instance.write(tx, "c0", "k", "c")
        yield from instance.commit(tx, commit_ts=5)

    contention = public_harness.run(
        [("holder", "H", holder), ("contender", "C", contender)]
    )
    assert contention.run.status is RunStatus.COMPLETED, contention.run.status
    assert contention.run.steps < 2000, contention.run.steps
    assert public_harness.park_while_holding(contention.run.trace) == (), (
        public_harness.park_while_holding(contention.run.trace)
    )
    assert contention.runtime.versions("c0", "k") == ((3, "h"), (5, "c"))

    def director(scene):
        instance = scene.instance
        tx = yield from instance.begin("T", 1)
        yield from instance.write(tx, "c0", "k", "new")
        yield from instance.prepare(tx)
        yield from instance.wake("R")
        yield from instance.park("T", "await-reader")
        yield from instance.decide(tx, commit_ts=5)
        yield from instance.apply("T", "c0")
        yield from instance.wake("R")

    def reader(scene):
        instance = scene.instance
        tx = yield from instance.begin("R", 10)
        yield from instance.park("R", "await-prepare")
        scene.marks["attempt"] = yield from instance.attempt_read(tx, "c0", "k")
        yield from instance.wake("T")
        yield from instance.park("R", "prepared-barrier")
        scene.marks["value"] = yield from instance.read(tx, "c0", "k")

    barrier = public_harness.run(
        [("director", "T", director), ("reader", "R", reader)]
    )
    assert barrier.run.status is RunStatus.COMPLETED, barrier.run.status
    assert barrier.run.steps < 2000, barrier.run.steps
    assert public_harness.park_while_holding(barrier.run.trace) == (), (
        public_harness.park_while_holding(barrier.run.trace)
    )
    assert barrier.scene.marks["attempt"] is None, barrier.scene.marks["attempt"]
    assert barrier.scene.marks["value"] == "new", barrier.scene.marks["value"]
