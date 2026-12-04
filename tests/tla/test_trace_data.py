"""Local checks for the TLA+ trace fixtures and the generated TraceData.

These tests never invoke TLC.  They establish that:

* every trace file is canonical JSON Lines (except the deliberately
  malformed row, which ``read_trace`` must reject);
* the generated ``TraceData.tla`` carries the public trace exactly, is
  byte-stable, and keeps the hidden witness maps separate;
* each illegal row differs from its base by exactly the documented
  public-field mutation;
* every legal row reaches its named interesting event; and
* the manifest covers every checked-in trace and every config.

The TLC acceptance/rejection matrix is observed remotely by
``run_trace_checks.sh``; these tests are the local, non-TLC half.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from harness.trace import ACTION_FIELDS, read_trace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MANIFEST = HERE / "trace_manifest.json"
TRACES = HERE / "traces"
TRACE_DATA = ROOT / "reference" / "tla" / "TraceData.tla"


def _load_generator():
    spec = importlib.util.spec_from_file_location(
        "tla_gen_trace_data", HERE / "gen_trace_data.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GEN = _load_generator()


def _manifest():
    with MANIFEST.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _events(path: Path):
    return GEN.read_events(path)


def _trace_rows(manifest):
    return [row for row in manifest["rows"] if row.get("trace")]


def _base_events(manifest, row):
    base = row.get("base")
    if base is None:
        return None
    return _events(TRACES / f"{base}.jsonl")


def _renumber(events):
    out = [dict(event) for event in events]
    for index, event in enumerate(out, start=1):
        event["seq"] = index
    return out


def test_manifest_covers_every_trace_and_config():
    manifest = _manifest()
    trace_rows = _trace_rows(manifest)
    names = {row["row"] for row in trace_rows}
    assert names == {
        "legal_c1",
        "legal_c2",
        "legal_t1",
        "legal_t3",
        "legal_t5_zombie",
        "illegal_conflicting_decision",
        "illegal_barrier_read",
        "illegal_abort_apply",
        "illegal_stale_epoch",
        "illegal_duplicate_apply",
        "illegal_t5_read_past",
        "illegal_no_commit",
        "illegal_no_vote_commit",
        "illegal_starvation",
        "illegal_incomplete_recovery",
        "illegal_malformed",
    }
    checked_in = {path.stem for path in TRACES.glob("*.jsonl")}
    assert checked_in == names
    assert checked_in == {Path(row["trace"]).stem for row in trace_rows}
    for row in manifest["rows"]:
        cfg = ROOT / row["cfg"]
        assert cfg.is_file, row["cfg"]
    # The model and liveness configs are the build marker and the liveness run.
    assert (ROOT / "reference" / "tla" / "Tessera.cfg").is_file()
    assert (ROOT / "reference" / "tla" / "TesseraLiveness.cfg").is_file()


def test_config_checks_properties_and_trace_kind():
    manifest = _manifest()
    for row in manifest["rows"]:
        text = (ROOT / row["cfg"]).read_text(encoding="utf-8")
        if row["kind"] == "model":
            assert "SPECIFICATION Spec" in text
        elif row["kind"] == "liveness":
            assert "SPECIFICATION SpecFaultFree" in text
            assert "P2_EventuallyApplied" in text
            assert "P5_Progress" in text
        else:
            assert f'TraceKind = "{row["trace_kind"]}"' in text, row["row"]
            expected = "FALSE" if row["kind"] in ("control", "malformed") else "TRUE"
            assert f"CheckProperties = {expected}" in text, row["row"]
            assert "SPECIFICATION TraceSpec" in text


def test_every_non_malformed_trace_is_canonical():
    manifest = _manifest()
    for row in _trace_rows(manifest):
        path = ROOT / row["trace"]
        if row["kind"] == "malformed":
            try:
                read_trace(path)
            except ValueError:
                continue
            raise AssertionError("malformed row unexpectedly accepted by read_trace")
        events = read_trace(path)
        assert [event.seq for event in events] == list(range(1, len(events) + 1))


def test_public_records_carry_only_frozen_fields():
    manifest = _manifest()
    for row in _trace_rows(manifest):
        for event in _events(ROOT / row["trace"]):
            action = event["action"]
            assert action in ACTION_FIELDS, (row["row"], action)
            expected = {"seq", "epoch", "action"} | set(ACTION_FIELDS[action])
            assert set(event) == expected, (row["row"], event)
            assert "writeset" not in event
            assert "extra" not in event


def test_generated_trace_data_matches_checked_in_file():
    manifest = _manifest()
    rendered = GEN.render_module(manifest)
    assert rendered == GEN.render_module(manifest)
    assert TRACE_DATA.read_text(encoding="utf-8") == rendered


def test_generated_trace_is_the_public_sequence():
    manifest = _manifest()
    rows = {row["row"]: row for row in GEN.build_rows(manifest)}
    for row in _trace_rows(manifest):
        path = ROOT / row["trace"]
        expected = _events(path)
        assert rows[row["row"]]["trace"] == expected, row["row"]
        # Witness maps are separate metadata, never event fields.
        for index, event in enumerate(expected):
            assert not any("writeset" in key for key in event)


def test_witness_maps_are_consistent():
    manifest = _manifest()
    for row in _trace_rows(manifest):
        meta = json.loads((ROOT / row["meta"]).read_text(encoding="utf-8"))
        events = _events(ROOT / row["trace"])
        writesets = {str(k): v for k, v in meta["writesets"].items()}
        values = {str(k): v for k, v in meta["values"].items()}
        read_ts = {str(k): v for k, v in meta["read_ts"].items()}
        begun = set()
        prepares = {}
        for index, event in enumerate(events, start=1):
            action = event["action"]
            if action == "begin":
                begun.add(event["txn"])
            if action == "prepare":
                prepares[(event["txn"], event["cell"])] = index
                assert str(index) in writesets, (row["row"], index)
                assert writesets[str(index)]
            if action == "write":
                assert str(index) in values, (row["row"], index)
            if action == "apply":
                key = (event["txn"], event["cell"])
                assert key in prepares, (row["row"], key)
                assert str(prepares[key]) in writesets
            if action == "read" and event["txn"] not in begun:
                assert str(index) in read_ts, (row["row"], index)
        for index in writesets:
            assert int(index) in range(1, len(events) + 1)
            assert events[int(index) - 1]["action"] == "prepare"
        for index in values:
            assert events[int(index) - 1]["action"] == "write"
        for index in read_ts:
            assert events[int(index) - 1]["action"] == "read"


def test_derived_t5_zombie_trace():
    manifest = _manifest()
    frozen = _events(TRACES / "illegal_t5_read_past.jsonl")
    derived = _events(TRACES / "legal_t5_zombie.jsonl")
    expected = _renumber(frozen[:9] + [frozen[10]])
    assert derived == expected
    assert len(derived) == 10
    assert derived[-1]["action"] == "read"
    assert derived[-1]["txn"] == "zombie-pump"
    assert derived[-1]["epoch"] == 0
    assert derived[8]["action"] == "recover"
    meta = json.loads((TRACES / "legal_t5_zombie.meta.json").read_text(encoding="utf-8"))
    assert meta["complete"] is False
    assert meta["read_ts"] == {"10": 10}


def test_documented_mutations():
    manifest = _manifest()
    for row in _trace_rows(manifest):
        if row["kind"] in ("legal",):
            continue
        name = row["row"]
        base = _base_events(manifest, row)
        actual = _events(ROOT / row["trace"])
        meta = json.loads((ROOT / row["meta"]).read_text(encoding="utf-8"))
        mutation = meta.get("mutation", {})
        if name == "illegal_conflicting_decision":
            event = mutation["event"]
            expected = _renumber(base[:17] + [event] + base[17:])
            assert actual == expected
            assert actual[17]["action"] == "decide"
            assert actual[17]["decision"] == "abort"
        elif name == "illegal_barrier_read":
            expected = _renumber(
                base[:7] + [mutation["to"]] + base[8:]
            )
            assert actual == expected
            assert actual[7]["action"] == "read_ok"
        elif name == "illegal_abort_apply":
            expected = _renumber(base[:16] + [mutation["to"]] + base[17:])
            assert actual == expected
            assert actual[16]["decision"] == "abort"
            assert actual[17]["action"] == "apply"
        elif name == "illegal_stale_epoch":
            expected = _renumber(base[:9] + [mutation["to"]])
            assert actual == expected
            assert actual[9]["action"] == "prepare"
            assert actual[9]["epoch"] == 0
        elif name == "illegal_duplicate_apply":
            event = mutation["event"]
            expected = _renumber(base[:26] + [event] + base[26:])
            assert actual == expected
            assert expected[25]["action"] == "apply"
            assert expected[26]["action"] == "apply"
            assert expected[25]["txn"] == expected[26]["txn"]
            assert expected[25]["cell"] == expected[26]["cell"]
        elif name == "illegal_t5_read_past":
            read_ok = mutation["event"]
            expected = _renumber(base[:9] + [read_ok] + [base[9]])
            assert actual == expected
            assert actual[9]["action"] == "read_ok"
            assert actual[9]["txn"] == "T"
            assert actual[10]["action"] == "read"
            assert actual[10]["txn"] == "zombie-pump"
        elif name == "illegal_no_commit":
            expected = []
            for event in base:
                if event["action"] == "vote":
                    event = dict(event, yes=False)
                elif event["action"] == "decide":
                    event = dict(event, decision="abort")
                elif event["action"] in ("apply", "read_ok"):
                    continue
                expected.append(event)
            assert actual == _renumber(expected)
            assert not any(event["action"] == "apply" for event in actual)
            assert not any(event["action"] == "read_ok" for event in actual)
            assert all(event["yes"] is False for event in actual if event["action"] == "vote")
            assert all(
                event["decision"] == "abort" for event in actual if event["action"] == "decide"
            )
        elif name == "illegal_starvation":
            head = _renumber(base[:13])
            assert actual[:13] == head
            assert len(actual) == 2006
            assert actual[13] == {
                "seq": 14,
                "epoch": 0,
                "action": "release",
                "owner": "C",
            }
            appended = actual[14:]
            assert appended
            for event in appended:
                assert event["epoch"] == 0
                assert event["action"] in ("acquire", "release")
                if event["action"] == "acquire":
                    assert event["ok"] is True and event["owner"] == "C"
                else:
                    assert event["owner"] == "C"
            meta = json.loads((TRACES / "illegal_starvation.meta.json").read_text(encoding="utf-8"))
            assert len(actual) - meta["requested_at"]["C"] > 2000
        elif name == "illegal_incomplete_recovery":
            expected = _renumber(
                [event for index, event in enumerate(base, start=1) if index not in (26, 28, 29)]
            )
            assert actual == expected
            assert not any(
                event["action"] == "apply" and event["txn"] == "T" and event["cell"] == "c1"
                for event in actual
            )
        elif name == "illegal_no_vote_commit":
            index = mutation["index"]
            expected = _renumber(
                [event for i, event in enumerate(base, start=1) if i != index]
            )
            assert actual == expected
            assert actual[index - 1]["action"] == "decide"
            assert not any(event["action"] == "vote" for event in actual)
        elif name == "illegal_malformed":
            expected = [dict(event) for event in base]
            expected[1]["seq"] = 3
            assert actual == expected
            assert actual[1]["seq"] != 2
        else:  # pragma: no cover - every row is handled above
            raise AssertionError(f"unhandled illegal row {name}")


def test_legal_rows_reach_their_witness_events():
    manifest = _manifest()
    traces = {
        row["row"]: _events(TRACES / f"{row['row']}.jsonl")
        for row in _trace_rows(manifest)
    }

    c1 = traces["legal_c1"]
    assert any(e["action"] == "crash" for e in c1)
    assert any(e["action"] == "recover" for e in c1)
    assert any(
        e["action"] == "read_ok" and e["txn"] == "R" and e["cell"] == "c1" and e["value"] == "old"
        for e in c1
    )
    assert any(
        e["action"] == "read_ok" and e["txn"] == "R" and e["cell"] == "c1" and e["value"] == "new"
        for e in c1
    )

    c2 = traces["legal_c2"]
    assert sum(1 for e in c2 if e["action"] == "decide" and e["decision"] == "commit") == 2
    assert sum(1 for e in c2 if e["action"] == "apply") == 4
    assert sum(1 for e in c2 if e["action"] == "read_ok") == 4

    t1 = traces["legal_t1"]
    failed = next(i for i, e in enumerate(t1) if e["action"] == "acquire" and e["owner"] == "C" and e["ok"] is False)
    park = next(i for i, e in enumerate(t1) if e["action"] == "park" and e["txn"] == "C")
    decide = next(i for i, e in enumerate(t1) if e["action"] == "decide" and e["txn"] == "C")
    assert failed < park < decide

    t3 = traces["legal_t3"]
    read = next(i for i, e in enumerate(t3) if e["action"] == "read" and e["txn"] == "R")
    park = next(i for i, e in enumerate(t3) if e["action"] == "park" and e["reason"] == "prepared-barrier")
    decide = next(i for i, e in enumerate(t3) if e["action"] == "decide" and e["txn"] == "T")
    read_ok = next(i for i, e in enumerate(t3) if e["action"] == "read_ok" and e["txn"] == "R")
    assert read < park < decide < read_ok

    t5z = traces["legal_t5_zombie"]
    recover = next(i for i, e in enumerate(t5z) if e["action"] == "recover")
    zombie = next(i for i, e in enumerate(t5z) if e["action"] == "read" and e["txn"] == "zombie-pump")
    assert recover < zombie
    assert t5z[zombie]["epoch"] == 0
