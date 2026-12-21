"""Generated-file classes separate our files from app state and tool output, with per-owner totals."""

import unittest
from pathlib import Path

from scripts.review.audit import generated_files
from scripts.review.audit.generated_files import (
    BENCH_REL,
    CACHE_REL,
    FRAMEWORK_STATE_REL,
    GRAPH_REL,
    OUTPUT_REL,
    SHARED_STATE_REL,
    TEST_REL,
    TRASH_REL,
)


def rel(*parts: str) -> Path:
    return Path(*parts)


class GeneratedFilesTests(unittest.TestCase):
    def test_bucket_separates_ours_app_and_tool(self):
        cases = {
            rel(*FRAMEWORK_STATE_REL, "strata", "desktop", "components", "control", "0.1.78", "x.py"): (
                "Strata control packages (all versions)",
                "app",
            ),
            rel(*FRAMEWORK_STATE_REL, "strata", "desktop", "components", "shapes", "q4_lite", "engine", "x.bin"): (
                "Strata shape engines",
                "app",
            ),
            rel(*FRAMEWORK_STATE_REL, "strata", "desktop", "other.txt"): ("Strata desktop other", "app"),
            rel(*FRAMEWORK_STATE_REL, "strata", "home", "config.json"): ("Strata app config and logs", "app"),
            rel(*FRAMEWORK_STATE_REL, "coding_agent", "deepseek", "runtime", "x.js"): (
                "DeepSeek client runtime",
                "app",
            ),
            rel(*FRAMEWORK_STATE_REL, "coding_agent", "pi", "agent", "session.jsonl"): (
                "Pi client state and sessions",
                "app",
            ),
            rel(*CACHE_REL, "pytest", "x"): ("tool caches", "ours"),
            rel(*SHARED_STATE_REL, "logs", "shared", "x.log"): ("logs", "ours"),
            rel(*TEST_REL, "shared", "x", "artifacts", "report.json"): ("test evidence", "ours"),
            rel(*BENCH_REL, "removed", "llm", "x", "artifacts", "report.json"): (
                "benchmark evidence (removed models)",
                "ours",
            ),
            rel(*BENCH_REL, "llm", "x", "artifacts", "report.json"): ("benchmark evidence", "ours"),
            rel(*OUTPUT_REL, "video", "x.mp4"): ("workspace output", "ours"),
            rel(*TRASH_REL, "2026-01-01", "model_admin", "x"): ("trash (moved by our tools, awaiting expiry)", "ours"),
            rel(*GRAPH_REL, "graph.json"): ("graphify index files", "ours"),
            rel(*GRAPH_REL, "cache", "x.json"): ("graphify analysis cache", "ours"),
        }
        for relative, expected in cases.items():
            with self.subTest(relative=relative):
                self.assertEqual(generated_files._bucket(relative), expected)

    def test_summarize_totals_each_owner(self):
        counts = {
            ("test evidence", "ours"): (3, 1024),
            ("tracked generated pages", "ours"): (2, 0),
            ("Strata desktop app state", "app"): (4, 2048),
            ("graphify index files", "ours"): (1, 512),
            ("logs", "ours"): (0, 0),
        }
        lines = generated_files._summarize(counts)
        self.assertEqual(lines[0], "Strata desktop app state: 4 files, 0.0 MiB [app]")
        self.assertEqual(lines[-3:], ["total app: 4", "total ours: 6", "total generated: 10"])


if __name__ == "__main__":
    unittest.main()
