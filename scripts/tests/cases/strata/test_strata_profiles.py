"""Strata screening guards, streamed accounting and fixed-answer grading without inference."""

import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.benchmarks.coding_agent import strata_profiles as screen
from scripts.config.strata.connections import StrataConnection
from scripts.tests.shared.paths import CasePaths
from scripts.tests.shared.process_fixtures import running_process


class StrataProfileTests(unittest.TestCase):
    def test_expression_grading_rejects_malformed_missing_and_extra_results(self):
        self.assertTrue(screen._grade("```json\n" + json.dumps(screen.EXPECTED) + "\n```")["exact"])
        for value in ("explanation", "[]", json.dumps(screen.EXPECTED + [0])):
            self.assertEqual(screen._grade(value)["passed"], 0)

    def test_the_deadline_guard_only_stops_the_owned_process(self):
        process = running_process(pid=123)
        killed: list[int] = []
        with CasePaths(__file__).temporary_directory() as folder:
            guard = screen.MemoryGuard(
                process,
                time.monotonic() - 1,
                Path(folder) / "ram.jsonl",
                memory=lambda: SimpleNamespace(available=2**30, percent=96),
                kill=killed.append,
            )
            guard.run()
        self.assertEqual(killed, [123])
        assert guard.reason is not None
        self.assertIn("time budget", guard.reason)

    def test_streamed_request_preserves_native_usage_and_first_token_time(self):
        class _Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def raise_for_status(self) -> None:
                pass

            def iter_lines(self):
                return iter(lines)

        chunks = [
            {"choices": [{"delta": {"content": "ok"}}]},
            {
                "choices": [],
                "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11},
                "timings": {"predicted_per_second": 35},
            },
        ]
        lines = [b"data: " + json.dumps(row).encode() for row in chunks] + [b"data: [DONE]"]
        connection = StrataConnection(Path("unused"), {"model_name": "swift"}, 1, "test-key")
        record = screen._request(
            connection, "prompt", 128, time.monotonic() + 60, post=lambda *_args, **_kwargs: _Response()
        )
        self.assertEqual(record["content"], "ok")
        self.assertTrue(record["accounting"]["usage_complete"])
        self.assertEqual(record["accounting"]["total_tokens"], 11)
        self.assertEqual(record["native_timings"]["predicted_per_second"], 35)
        self.assertIsNotNone(record["first_token_seconds"])
        self.assertNotIn("test-key", json.dumps(record))
