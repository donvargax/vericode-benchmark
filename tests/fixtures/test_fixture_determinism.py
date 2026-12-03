"""Contract: every fixture is byte-stable across two runs and replay.

Two independent ``Tape.run()`` calls must produce identical canonical trace
bytes, schedule, step count and status; the written bytes must round-trip
through ``read_trace``; and replaying the recorded schedule must reproduce
the same bytes and step count.
"""

from __future__ import annotations

import pathlib
import tempfile
import unittest

from fixtures import registry
from harness.trace import read_trace


class FixtureDeterminismTests(unittest.TestCase):
    def test_every_fixture_is_byte_stable_across_two_runs(self):
        for fixture in registry.FIXTURES:
            fixture_id = fixture.tape.id
            with self.subTest(fixture=fixture_id):
                first = fixture.tape.run()
                second = fixture.tape.run()

                self.assertEqual(
                    first.trace_bytes(),
                    second.trace_bytes(),
                    f"{fixture_id}: two runs produced different trace bytes",
                )
                self.assertEqual(
                    first.run.schedule,
                    second.run.schedule,
                    f"{fixture_id}: two runs recorded different schedules",
                )
                self.assertEqual(
                    first.run.steps,
                    second.run.steps,
                    f"{fixture_id}: two runs took different step counts",
                )
                self.assertEqual(
                    first.run.status,
                    second.run.status,
                    f"{fixture_id}: two runs ended in different statuses",
                )

                with tempfile.TemporaryDirectory() as directory:
                    path = pathlib.Path(directory) / "trace.jsonl"
                    path.write_bytes(first.trace_bytes())
                    self.assertEqual(
                        read_trace(path),
                        list(first.run.trace),
                        f"{fixture_id}: canonical bytes did not round-trip",
                    )

                replayed = first.replay()
                self.assertEqual(
                    replayed.trace_bytes(),
                    first.trace_bytes(),
                    f"{fixture_id}: replay produced different trace bytes",
                )
                self.assertEqual(
                    replayed.run.steps,
                    first.run.steps,
                    f"{fixture_id}: replay took a different step count",
                )
