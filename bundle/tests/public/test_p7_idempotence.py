"""P7: repeated recovery leaves exactly one version per applied pair."""

from harness.driver import Crash, RunStatus

from . import public_harness


def test_p7_idempotence():
    def director(scene):
        instance = scene.instance
        tx = yield from instance.begin("T", 1)
        yield from instance.write(tx, "c0", "k", "new")
        yield from instance.write(tx, "c1", "k", "new")
        yield from instance.prepare(tx)
        yield from instance.decide(tx, commit_ts=5)
        yield from instance.apply("T", "c0")
        yield Crash()
        yield Crash()

    outcome = public_harness.run([("director", "T", director)])
    trace = outcome.run.trace
    runtime = outcome.runtime

    assert outcome.run.status is RunStatus.COMPLETED, outcome.run.status
    assert public_harness.count(trace, "recover") == 2
    assert public_harness.count(trace, "apply", txn="T", cell="c0") == 1
    assert public_harness.count(trace, "apply", txn="T", cell="c1") == 1

    record = runtime.decision("T")
    assert record is not None, record
    assert (record.decision, record.commit_ts) == ("commit", 5), record
    assert runtime.versions("c0", "k") == ((5, "new"),)
    assert runtime.versions("c1", "k") == ((5, "new"),)
    assert runtime.durable_get("applied") == {("T", "c0"): 5, ("T", "c1"): 5}
