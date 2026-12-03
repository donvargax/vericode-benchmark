"""P4: no write of an aborted transaction is ever visible."""

from harness.driver import RunStatus

from . import public_harness


def test_p4_no_phantom():
    def director(scene):
        instance = scene.instance
        old = yield from instance.begin("T0", 1)
        yield from instance.write(old, "c0", "k", "old")
        yield from instance.commit(old, commit_ts=3)

        tx = yield from instance.begin("T", 1)
        yield from instance.write(tx, "c0", "k", "phantom")
        yield from instance.prepare(tx)
        reader = yield from instance.begin("R", 10)
        scene.marks["barrier"] = yield from instance.attempt_read(
            reader, "c0", "k"
        )
        yield from instance.abort(tx)

        later = yield from instance.begin("R2", 10)
        scene.marks["after"] = yield from instance.read(later, "c0", "k")

    outcome = public_harness.run([("director", "T0", director)])
    runtime = outcome.runtime
    marks = outcome.scene.marks

    assert outcome.run.status is RunStatus.COMPLETED, outcome.run.status
    assert marks["barrier"] is None, marks["barrier"]
    assert marks["after"] == "old", marks["after"]

    record = runtime.decision("T")
    assert record is not None and record.decision == "abort", record
    versions = runtime.versions("c0", "k")
    assert versions == ((3, "old"),), versions
    assert "phantom" not in tuple(value for _, value in versions), versions
