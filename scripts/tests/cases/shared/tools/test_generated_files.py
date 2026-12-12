"""Generated-file classes separate our files from app state and tool output, with per-owner totals."""

import unittest
from pathlib import Path

from scripts.tools.diagnostics import generated_files


class GeneratedFilesTests(unittest.TestCase):
    def test_bucket_separates_ours_app_and_tool(self):
        cases = {
            "runs/state/strata/desktop/engine.dll": ("state/strata (Strata desktop app)", "app"),
            "runs/state/coding_agent/pi/agent/session.jsonl": ("state/coding_agent (client sessions)", "app"),
            "runs/state/cache/pytest/x": ("state/cache (tool caches)", "tool"),
            "runs/state/temp/runs/x": ("state/temp", "ours"),
            "runs/tests/shared/x/artifacts/report.json": ("test evidence", "ours"),
            "data/benchmarks/removed/llm/x/artifacts/report.json": ("benchmark evidence (removed models)", "ours"),
            "data/benchmarks/llm/x/artifacts/report.json": ("benchmark evidence", "ours"),
            "data/output/video/x.mp4": ("workspace output", "ours"),
            "trash/2026-01-01/model_admin/x": ("trash (moved by our tools, awaiting expiry)", "ours"),
            "graphify-out/graph.json": ("graphify index", "tool"),
        }
        for relative, expected in cases.items():
            with self.subTest(relative=relative):
                self.assertEqual(generated_files.bucket(Path(relative)), expected)

    def test_summarize_totals_each_owner(self):
        counts = {
            ("test evidence", "ours"): 3,
            ("tracked generated pages", "ours"): 2,
            ("state/strata (Strata desktop app)", "app"): 4,
            ("graphify index", "tool"): 1,
            ("state/logs", "ours"): 0,
        }
        lines = generated_files.summarize(counts)
        self.assertEqual(lines[-4:], ["total app: 4", "total ours: 5", "total tool: 1", "total generated: 10"])


if __name__ == "__main__":
    unittest.main()
