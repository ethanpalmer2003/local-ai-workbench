"""Gate scopes: content at commit, environment at push, and --local or --all for machine checks."""

import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.review import __main__ as gate


def _names(argv: list[str], pushing: bool = False) -> list[str]:
    captured: dict[str, list[str]] = {}
    with (
        patch.object(
            gate, "run_and_report", lambda sections, summary: captured.setdefault("n", [s.name for s in sections])
        ),
        patch.object(gate, "_package_summary", lambda: {}),
        patch.object(gate, "_prune_after_run"),
        patch.object(gate, "write_timings", lambda: Path("timings.json")),
    ):
        gate.full_gate(argv, pushing=pushing)
    return captured["n"]


class GateScopeTests(unittest.TestCase):
    def test_a_commit_runs_local_state_and_leaves_the_environment_to_push(self):
        names = set(_names(["--summary"]))
        self.assertIn("local state", names)
        self.assertTrue(names.isdisjoint(gate.ENV_SECTIONS))
        self.assertIn("layout", names)

    def test_a_push_adds_the_environment_sections(self):
        names = set(_names(["--summary"], pushing=True))
        self.assertTrue(names >= gate.ENV_SECTIONS)

    def test_the_local_gate_runs_only_local_sections(self):
        self.assertEqual(set(_names(["--local", "--summary"])), set(gate.LOCAL_SECTIONS))

    def test_all_runs_both_gates(self):
        names = set(_names(["--all", "--summary"]))
        self.assertTrue(set(gate.LOCAL_SECTIONS) <= names)
        self.assertIn("layout", names)
