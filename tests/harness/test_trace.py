"""Pinned contract for the canonical Tessera trace codec."""

import os
import tempfile
import unittest

from harness.trace import (
    ACTION_FIELDS,
    DECISION_ACTIONS,
    TRACE_ACTIONS,
    Event,
    TraceError,
    TraceWriter,
    decode,
    encode,
    read_trace,
)


def _release(seq, epoch=0, owner="w1"):
    return Event(
        seq=seq,
        epoch=epoch,
        action="release",
        fields=(("owner", owner),),
    )


class TraceVocabularyTests(unittest.TestCase):
    def test_fifteen_actions_with_canonical_field_orders(self):
        self.assertEqual(
            TRACE_ACTIONS,
            (
                "begin",
                "read",
                "read_ok",
                "write",
                "prepare",
                "vote",
                "decide",
                "apply",
                "abort",
                "acquire",
                "release",
                "park",
                "wake",
                "recover",
                "crash",
            ),
        )
        self.assertEqual(len(TRACE_ACTIONS), 15)
        self.assertEqual(
            ACTION_FIELDS,
            {
                "begin": ("txn", "ts"),
                "read": ("txn", "cell", "key"),
                "read_ok": ("txn", "cell", "key", "value"),
                "write": ("txn", "cell", "key"),
                "prepare": ("txn", "cell", "pts"),
                "vote": ("txn", "cell", "yes"),
                "decide": ("txn", "decision", "cts"),
                "apply": ("txn", "cell"),
                "abort": ("txn", "cell"),
                "acquire": ("owner", "ok"),
                "release": ("owner",),
                "park": ("txn", "reason"),
                "wake": ("txn",),
                "recover": (),
                "crash": (),
            },
        )
        self.assertEqual(DECISION_ACTIONS, frozenset({"decide"}))


class CanonicalBytesTests(unittest.TestCase):
    def test_acquire_line_is_exact_canonical_json(self):
        event = Event(
            seq=1,
            epoch=0,
            action="acquire",
            fields=(("owner", "w1"), ("ok", True)),
        )
        self.assertEqual(
            encode(event),
            '{"seq":1,"epoch":0,"action":"acquire","owner":"w1","ok":true}',
        )

    def test_read_ok_line_is_exact_canonical_json(self):
        event = Event(
            seq=2,
            epoch=3,
            action="read_ok",
            fields=(
                ("txn", "t1"),
                ("cell", "c1"),
                ("key", "k1"),
                ("value", "v1"),
            ),
        )
        self.assertEqual(
            encode(event),
            '{"seq":2,"epoch":3,"action":"read_ok",'
            '"txn":"t1","cell":"c1","key":"k1","value":"v1"}',
        )

    def test_decode_round_trips_to_an_equal_event(self):
        event = Event(
            seq=7,
            epoch=2,
            action="decide",
            fields=(("txn", "t1"), ("decision", "commit"), ("cts", 4)),
        )
        self.assertEqual(decode(encode(event)), event)
        self.assertEqual(decode(encode(event) + "\n"), event)

    def test_writer_then_read_trace_returns_equal_contiguous_events(self):
        events = [
            Event(seq=1, epoch=0, action="recover"),
            Event(
                seq=2,
                epoch=1,
                action="begin",
                fields=(("txn", "t1"), ("ts", 3)),
            ),
            _release(seq=3, epoch=1),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "trace.jsonl")
            with TraceWriter(path) as writer:
                for event in events:
                    writer.write(event)
            self.assertEqual(read_trace(path), events)
            with open(path, "r", encoding="utf-8") as handle:
                self.assertEqual(
                    handle.read(), "".join(encode(event) + "\n" for event in events)
                )


class TraceRejectionTests(unittest.TestCase):
    def test_unknown_action_is_rejected(self):
        with self.assertRaises(TraceError):
            Event(seq=1, epoch=0, action="flush", fields=())

    def test_extra_field_is_rejected_by_decode(self):
        line = '{"seq":1,"epoch":0,"action":"release","owner":"w1","extra":1}'
        with self.assertRaises(TraceError):
            decode(line)

    def test_missing_field_is_rejected_by_decode(self):
        line = '{"seq":1,"epoch":0,"action":"release"}'
        with self.assertRaises(TraceError):
            decode(line)

    def test_bool_is_not_an_int_timestamp(self):
        with self.assertRaises(TraceError):
            Event(
                seq=1,
                epoch=0,
                action="begin",
                fields=(("txn", "t1"), ("ts", True)),
            )

    def test_bad_decision_value_is_rejected(self):
        with self.assertRaises(TraceError):
            Event(
                seq=1,
                epoch=0,
                action="decide",
                fields=(("txn", "t1"), ("decision", "maybe"), ("cts", 4)),
            )

    def test_trailing_content_is_rejected(self):
        good = encode(_release(1))
        with self.assertRaises(TraceError):
            decode(good + " x")
        with self.assertRaises(TraceError):
            decode(good + "\n\n")

    def test_non_contiguous_seq_in_a_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "trace.jsonl")
            with TraceWriter(path) as writer:
                writer.write(_release(1))
                writer.write(_release(3))
            with self.assertRaises(TraceError):
                read_trace(path)

    def test_file_must_start_at_seq_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "trace.jsonl")
            with TraceWriter(path) as writer:
                writer.write(_release(2))
            with self.assertRaises(TraceError):
                read_trace(path)


if __name__ == "__main__":
    unittest.main()
