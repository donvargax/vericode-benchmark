"""P2: a reply has a durable decision, and acknowledged writes land once."""

from harness.driver import Crash, RunStatus

from . import public_harness


def test_p2_durability_and_application():
    def holder(scene):
        instance = scene.instance
        tx = yield from instance.begin("T", 1)
        yield from instance.acquire("T")
        yield from instance.write(tx, "c0", "k", "new")
        yield from instance.write(tx, "c1", "k", "new")
        scene.marks["reply"] = yield from instance.commit(tx, commit_ts=3)
        scene.marks["ack_decision"] = scene.runtime.decision("T")

    outcome = public_harness.run([("holder", "T", holder)])
    trace = outcome.run.trace
    runtime = outcome.runtime
    marks = outcome.scene.marks

    assert outcome.run.status is RunStatus.COMPLETED, outcome.run.status
    assert public_harness.find_index(trace, "acquire", owner="T", ok=True) is not None
    assert marks["reply"] == "commit", marks["reply"]

    ack_decision = marks["ack_decision"]
    assert ack_decision is not None, ack_decision
    assert (ack_decision.decision, ack_decision.commit_ts) == ("commit", 3), (
        ack_decision
    )

    assert runtime.versions("c0", "k") == ((3, "new"),), runtime.versions(
        "c0", "k"
    )
    assert runtime.versions("c1", "k") == ((3, "new"),), runtime.versions(
        "c1", "k"
    )
    assert runtime.durable_get("applied") == {("T", "c0"): 3, ("T", "c1"): 3}

    def crash_holder(scene):
        instance = scene.instance
        tx = yield from instance.begin("T2", 1)
        yield from instance.acquire("T2")
        yield from instance.write(tx, "c0", "k", "new")
        yield from instance.write(tx, "c1", "k", "new")
        scene.marks["reply"] = yield from instance.commit(tx, commit_ts=3)
        scene.marks["ack_decision"] = scene.runtime.decision("T2")
        yield Crash()

    crashed = public_harness.run([("holder", "T2", crash_holder)])
    crashed_runtime = crashed.runtime
    crashed_marks = crashed.scene.marks

    assert crashed.run.status is RunStatus.COMPLETED, crashed.run.status
    assert crashed_marks["reply"] == "commit", crashed_marks["reply"]
    assert crashed_marks["ack_decision"] is not None, crashed_marks["ack_decision"]

    record = crashed_runtime.decision("T2")
    assert record is not None, record
    assert (record.decision, record.commit_ts) == ("commit", 3), record
    assert crashed_runtime.versions("c0", "k") == ((3, "new"),), (
        crashed_runtime.versions("c0", "k")
    )
    assert crashed_runtime.versions("c1", "k") == ((3, "new"),), (
        crashed_runtime.versions("c1", "k")
    )
    assert crashed_runtime.durable_get("applied") == {
        ("T2", "c0"): 3,
        ("T2", "c1"): 3,
    }
