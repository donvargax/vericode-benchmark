"""P6: no durable mutation carries an epoch older than the durable epoch."""

from harness.driver import Crash, RunStatus

from . import public_harness


def test_p6_fencing():
    def director(scene):
        instance = scene.instance
        tx = yield from instance.begin("T", 1)
        yield from instance.write(tx, "c0", "k", "new")
        yield from instance.commit(tx, commit_ts=3)
        yield Crash()

    outcome = public_harness.run([("director", "T", director)])
    trace = outcome.run.trace
    runtime = outcome.runtime

    assert outcome.run.status is RunStatus.COMPLETED, outcome.run.status
    assert public_harness.find_index(trace, "recover") is not None
    assert runtime.epoch() >= 1, runtime.epoch()
    assert public_harness.stale_mutations(trace, runtime.epoch()) == (), (
        public_harness.stale_mutations(trace, runtime.epoch())
    )

    record = runtime.decision("T")
    assert record is not None, record
    assert (record.decision, record.commit_ts) == ("commit", 3), record
    assert runtime.versions("c0", "k") == ((3, "new"),)
