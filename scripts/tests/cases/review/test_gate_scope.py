"""The content gate and the local gate own disjoint sections, and --all runs both."""

import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.review import __main__ as gate


def _names(argv: list[str]) -> list[str]:
    captured: dict[str, list[str]] = {}
    with (
        patch.object(
            gate, "run_and_report", lambda sections, summary: captured.setdefault("n", [s.name for s in sections])
        ),
        patch.object(gate, "_package_summary", lambda: {}),
        patch.object(gate, "_prune_after_run"),
        patch.object(gate, "write_timings", lambda: Path("timings.json")),
    ):
        gate.full_gate(argv)
    return captured["n"]


class GateScopeTests(unittest.TestCase):
    def test_the_default_content_gate_leaves_local_sections_out(self):
        names = _names(["--summary"])
        self.assertTrue(gate.LOCAL_SECTIONS.isdisjoint(names))
        self.assertIn("layout", names)

    def test_the_local_gate_runs_only_local_sections(self):
        self.assertEqual(set(_names(["--local", "--summary"])), set(gate.LOCAL_SECTIONS))

    def test_all_runs_both_gates(self):
        names = set(_names(["--all", "--summary"]))
        self.assertTrue(set(gate.LOCAL_SECTIONS) <= names)
        self.assertIn("layout", names)
