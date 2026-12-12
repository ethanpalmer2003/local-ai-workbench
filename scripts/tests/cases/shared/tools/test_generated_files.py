"""Generated-file classes separate our files from app state and tool output, with per-owner totals."""

import unittest
from pathlib import Path

from scripts.tools.diagnostics import generated_files
from scripts.tools.diagnostics.generated_files import BENCH_REL, GRAPH_REL, OUTPUT_REL, STATE_REL, TEST_REL, TRASH_REL


def rel(*parts: str) -> Path:
    return Path(*parts)


class GeneratedFilesTests(unittest.TestCase):
    def test_bucket_separates_ours_app_and_tool(self):
        cases = {
            rel(*STATE_REL, "strata", "desktop", "engine.dll"): ("Strata desktop app state", "app"),
            rel(*STATE_REL, "coding_agent", "pi", "agent", "session.jsonl"): ("coding-client sessions", "app"),
            rel(*STATE_REL, "cache", "pytest", "x"): ("tool caches", "tool"),
            rel(*STATE_REL, "temp", "runs", "x"): ("temp", "ours"),
            rel(*TEST_REL, "shared", "x", "artifacts", "report.json"): ("test evidence", "ours"),
            rel(*BENCH_REL, "removed", "llm", "x", "artifacts", "report.json"): (
                "benchmark evidence (removed models)",
                "ours",
            ),
            rel(*BENCH_REL, "llm", "x", "artifacts", "report.json"): ("benchmark evidence", "ours"),
            rel(*OUTPUT_REL, "video", "x.mp4"): ("workspace output", "ours"),
            rel(*TRASH_REL, "2026-01-01", "model_admin", "x"): ("trash (moved by our tools, awaiting expiry)", "ours"),
            rel(*GRAPH_REL, "graph.json"): ("graphify index", "tool"),
        }
        for relative, expected in cases.items():
            with self.subTest(relative=relative):
                self.assertEqual(generated_files.bucket(relative), expected)

    def test_summarize_totals_each_owner(self):
        counts = {
            ("test evidence", "ours"): 3,
            ("tracked generated pages", "ours"): 2,
            ("Strata desktop app state", "app"): 4,
            ("graphify index", "tool"): 1,
            ("logs", "ours"): 0,
        }
        lines = generated_files.summarize(counts)
        self.assertEqual(lines[-4:], ["total app: 4", "total ours: 5", "total tool: 1", "total generated: 10"])


if __name__ == "__main__":
    unittest.main()
