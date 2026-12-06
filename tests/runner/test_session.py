"""Session JSONL accounting: exact totals, tolerances, and robustness."""

from __future__ import annotations

import json

import pytest

from runner import session


def _write(path, records, *, trailing_newline=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(record) + "\n" for record in records)
    if not trailing_newline:
        text = text.rstrip("\n")
    path.write_text(text, encoding="utf-8")


def _header(session_id="sess-a", parent=None):
    record = {"type": "session", "version": 3, "id": session_id,
              "timestamp": "2026-12-03T10:00:00.000Z"}
    if parent:
        record["parentSession"] = parent
    return record


def _assistant(record_id="m1", usage=None, context=None, timestamp="2026-12-03T10:00:01.000Z"):
    message = {"role": "assistant", "content": []}
    if usage is not None:
        message["usage"] = usage
    if context is not None:
        message["contextSnapshot"] = {"promptTokens": context}
    return {"type": "message", "id": record_id, "timestamp": timestamp, "message": message}


def _usage(total=175, input_=100, output=50, cache_read=25, cache_write=0, cost=0.006):
    value = {
        "input": input_,
        "output": output,
        "cacheRead": cache_read,
        "cacheWrite": cache_write,
        "totalTokens": total,
    }
    if cost is not None:
        value["cost"] = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0,
                         "total": cost}
    return value


def test_token_reconciliation(tmp_path):
    sessions = tmp_path / "sessions"
    _write(
        sessions / "session.jsonl",
        [
            _header(),
            {"type": "message", "id": "u1", "timestamp": "2026-12-03T10:00:00.500Z",
             "message": {"role": "user", "content": []}},
            _assistant("m1", _usage(), context=125),
            {"type": "model_usage", "id": "aux1",
             "timestamp": "2026-12-03T10:00:02.000Z", "purpose": "auto-thinking",
             "usage": _usage(total=15, input_=10, output=5, cache_read=0, cost=0.0003)},
            {"type": "custom", "customType": "tool_execution_start", "id": "t1",
             "timestamp": "2026-12-03T10:00:03.000Z", "data": {}},
        ],
    )
    accounting = session.account(sessions)

    assert accounting.request_tokens == 175
    assert accounting.component_tokens == 175
    assert accounting.context_tokens == 175
    assert accounting.covered_request_tokens == 175
    assert accounting.components_ok is True
    assert accounting.context_ok is True
    assert accounting.reconciled is True
    assert accounting.complete is True
    assert accounting.requests == 1
    assert accounting.auxiliary_requests == 1
    assert accounting.auxiliary_tokens == 15
    assert accounting.auxiliary_component_tokens == 15
    assert accounting.auxiliary_components_ok is True
    assert accounting.tools == 1
    assert accounting.turns == 1
    assert accounting.cost_usd == pytest.approx(0.0063)
    assert accounting.auxiliary_cost_usd == pytest.approx(0.0003)
    assert accounting.cost_missing == 0
    assert accounting.malformed == 0
    assert accounting.first_record_ts == "2026-12-03T10:00:00.000Z"
    assert accounting.last_record_ts == "2026-12-03T10:00:03.000Z"
    assert accounting.files[0].parent_session is None
    assert accounting.files[0].session_id == "sess-a"


def test_context_snapshot_accounts_for_cache_write(tmp_path):
    """promptTokens covers cacheWrite; the context total adds only output."""
    sessions = tmp_path / "with-cache-write"
    _write(
        sessions / "session.jsonl",
        [
            _header(),
            _assistant(
                "m1",
                _usage(total=10371, input_=3, output=93, cache_read=0,
                       cache_write=10275, cost=0.01),
                context=10278,
            ),
        ],
    )
    accounting = session.account(sessions)

    assert accounting.request_tokens == 10371
    assert accounting.component_tokens == 10371
    assert accounting.context_tokens == 10371
    assert accounting.covered_request_tokens == 10371
    assert accounting.context_mismatches == 0
    assert accounting.components_ok is True
    assert accounting.context_ok is True
    assert accounting.reconciled is True


def test_context_snapshot_regression_omitting_cache_write(tmp_path):
    """The old promptTokens == input + cacheRead equality is a mismatch."""
    sessions = tmp_path / "regression"
    _write(
        sessions / "session.jsonl",
        [
            _header(),
            _assistant(
                "m1",
                _usage(total=10371, input_=3, output=93, cache_read=0,
                       cache_write=10275, cost=0.01),
                context=3,
            ),
        ],
    )
    accounting = session.account(sessions)

    assert accounting.component_tokens == accounting.request_tokens == 10371
    assert accounting.components_ok is True
    assert accounting.context_mismatches == 1
    assert accounting.context_ok is False
    assert accounting.reconciled is False


def test_tolerance_accepts_half_percent_and_rejects_two_percent(tmp_path):
    assert session.tolerance_ok(1000, 995) is True
    assert session.tolerance_ok(1000, 980) is False

    sessions = tmp_path / "sessions"
    _write(
        sessions / "near.jsonl",
        [_header(), _assistant("m1", _usage(total=1000, input_=600, output=100,
                                             cache_read=295), context=895)],
    )
    near = session.account(sessions)
    assert near.component_tokens == 995
    assert near.components_ok is True
    assert near.reconciled is True

    sessions2 = tmp_path / "sessions2"
    _write(
        sessions2 / "far.jsonl",
        [_header(), _assistant("m1", _usage(total=1000, input_=600, output=100,
                                             cache_read=280), context=880)],
    )
    far = session.account(sessions2)
    assert far.component_tokens == 980
    assert far.components_ok is False
    assert far.reconciled is False


def test_malformed_and_missing_usage(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "MAX_LINE_BYTES", 4096)
    sessions = tmp_path / "sessions"
    base = sessions / "a.jsonl"
    base.parent.mkdir(parents=True)

    lines = [
        json.dumps(_header()),
        json.dumps(_assistant("m1", _usage(), context=125)),
        "not json",
        json.dumps(_assistant("m2", None)),
        json.dumps(_assistant("m3", _usage(total=100, input_=50, output=25,
                                           cache_read=25, cost=None), context=75)),
        "x" * 5000,
        '{"type": "message", "id": "truncated"',
    ]
    base.write_text("\n".join(lines), encoding="utf-8")

    _write(
        sessions / "b.jsonl",
        [_header("sess-a"), _assistant("m1", _usage(), context=125)],
    )
    _write(
        sessions / "sub" / "child.jsonl",
        [_header("sess-child", parent="/parent/session.jsonl"),
         _assistant("c1", _usage(total=10, input_=5, output=5, cache_read=0,
                                 cost=0.0001), context=5)],
    )

    accounting = session.account(sessions)

    assert accounting.malformed == 1
    assert accounting.truncated_tail == 1
    assert accounting.oversize == 1
    assert accounting.requests_without_usage == 1
    assert accounting.cost_missing == 1
    assert accounting.duplicates == 1
    assert accounting.complete is False
    assert accounting.reconciled is False
    # m1 counted once (a.jsonl), m3 and the child counted; m2 has no usage.
    assert accounting.requests == 4
    assert accounting.request_tokens == 175 + 100 + 10
    assert len(accounting.files) == 3
    child = [report for report in accounting.files if report.path.endswith("child.jsonl")][0]
    assert child.parent_session == "/parent/session.jsonl"
    assert child.session_id == "sess-child"
    assert accounting.errors
    assert any("malformed line" in error for error in accounting.errors)


def test_missing_directory_is_empty(tmp_path):
    accounting = session.account(tmp_path / "absent")
    assert accounting.reconciled is None
    assert accounting.complete is True
    assert accounting.files == []
    assert accounting.request_tokens == 0


def test_symlinked_transcript_is_skipped(tmp_path):
    sessions = tmp_path / "sessions"
    real = tmp_path / "real.jsonl"
    _write(real, [_header(), _assistant("m1", _usage(), context=125)])
    sessions.mkdir()
    (sessions / "link.jsonl").symlink_to(real)
    accounting = session.account(sessions)
    assert accounting.symlink_skipped == 1
    assert accounting.reconciled is None


def test_parse_session_file_reports_one_file(tmp_path):
    path = tmp_path / "sessions" / "one.jsonl"
    _write(path, [_header(), _assistant("m1", _usage(), context=125)])
    report = session.parse_session_file(path, tmp_path / "sessions")
    assert report.path == "one.jsonl"
    assert report.tokens == 175
    assert report.context_tokens == 175
    assert report.context_snapshots == 1


def test_opencode_events_are_accounted(tmp_path):
    import json as _json
    from runner import session

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    events = [
        {"type": "step_start", "timestamp": 1796520001561, "sessionID": "ses_1", "part": {"id": "p0"}},
        {"type": "tool_use", "timestamp": 1796520002176, "sessionID": "ses_1", "part": {"id": "p1"}},
        {"type": "step_finish", "timestamp": 1796520002183, "sessionID": "ses_1",
         "part": {"id": "p2", "cost": 0,
                  "tokens": {"input": 100, "output": 10, "reasoning": 5,
                             "cache": {"read": 50, "write": 0}}}},
        {"type": "step_finish", "timestamp": 1796520004000, "sessionID": "ses_1",
         "part": {"id": "p3", "tokens": {"input": 200, "output": 20, "reasoning": 0,
                                         "cache": {"read": 150, "write": 0}}}},
        {"type": "step_finish", "timestamp": 1796520004000, "sessionID": "ses_1",
         "part": {"id": "p3", "tokens": {"input": 200, "output": 20, "reasoning": 0,
                                         "cache": {"read": 150, "write": 0}}}},
    ]
    (sessions / "events.jsonl").write_text("\n".join(_json.dumps(e) for e in events) + "\n")
    accounting = session.account(sessions)
    assert accounting.requests == 2
    assert accounting.tools == 1
    assert accounting.duplicates == 1
    assert accounting.request_tokens == 100 + 15 + 50 + 200 + 20 + 150
    assert accounting.components_ok and accounting.reconciled
    assert accounting.first_record_ts.endswith("Z")
    assert accounting.cost_usd == 0
