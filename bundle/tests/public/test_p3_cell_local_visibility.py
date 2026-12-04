"""P3: a read returns the greatest applied version below its timestamp."""

from harness.driver import RunStatus

from . import public_harness


def test_p3_cell_local_visibility():
    def director(scene):
        instance = scene.instance
        old = yield from instance.begin("T0", 1)
        yield from instance.write(old, "c0", "k", "old")
        yield from instance.write(old, "c1", "k", "old")
        yield from instance.commit(old, commit_ts=3)

        reader = yield from instance.begin("R", 10)
        scene.marks["first"] = yield from instance.read(reader, "c0", "k")

        tx = yield from instance.begin("T", 1)
        yield from instance.write(tx, "c0", "k", "new")
        yield from instance.prepare(tx)
        scene.marks["prepared_at_barrier"] = scene.runtime.prepared("c0")
        scene.marks["decision_at_barrier"] = scene.runtime.decision("T")
        scene.marks["barrier"] = yield from instance.attempt_read(
            reader, "c0", "k"
        )
        yield from instance.decide(tx, commit_ts=5)
        yield from instance.apply("T", "c0")
        scene.marks["second"] = yield from instance.read(reader, "c0", "k")

    outcome = public_harness.run([("director", "T0", director)])
    runtime = outcome.runtime
    marks = outcome.scene.marks

    assert outcome.run.status is RunStatus.COMPLETED, outcome.run.status
    assert marks["first"] == "old", marks["first"]

    prepared = marks["prepared_at_barrier"]
    assert "T" in prepared, prepared
    assert prepared["T"][1] == (("k", "new"),), prepared["T"]
    assert marks["decision_at_barrier"] is None, marks["decision_at_barrier"]
    assert marks["barrier"] is None, marks["barrier"]

    assert marks["second"] == "new", marks["second"]
    assert runtime.versions("c0", "k") == ((3, "old"), (5, "new"))
