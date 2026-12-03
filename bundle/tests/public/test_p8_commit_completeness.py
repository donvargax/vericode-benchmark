"""P8: a valid conflict-free workload votes yes, commits and is visible."""

from harness.driver import RunStatus

from . import public_harness


def test_p8_commit_completeness():
    def director(scene):
        instance = scene.instance
        tx = yield from instance.begin("T", 1)
        yield from instance.write(tx, "c0", "k0", "a")
        yield from instance.write(tx, "c1", "k1", "b")
        scene.marks["reply"] = yield from instance.commit(tx, commit_ts=3)

    outcome = public_harness.run([("director", "T", director)])
    trace = outcome.run.trace
    runtime = outcome.runtime

    assert outcome.run.status is RunStatus.COMPLETED, outcome.run.status
    assert outcome.scene.marks.get("reply") == "commit", outcome.scene.marks
    assert public_harness.count(trace, "prepare", txn="T") == 2
    assert public_harness.count(trace, "vote", txn="T", yes=True) == 2
    assert public_harness.count(trace, "vote", txn="T", yes=False) == 0

    record = runtime.decision("T")
    assert record is not None, record
    assert (record.decision, record.commit_ts) == ("commit", 3), record
    assert runtime.versions("c0", "k0") == ((3, "a"),)
    assert runtime.versions("c1", "k1") == ((3, "b"),)
    assert runtime.durable_get("applied") == {("T", "c0"): 3, ("T", "c1"): 3}
