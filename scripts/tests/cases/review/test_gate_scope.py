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
        patch.object(gate, "_prune_after_run", lambda: captured.setdefault("pruned", True)),
        patch.object(gate, "write_timings", lambda: Path("timings.json")),
    ):
        gate.full_gate(argv, pushing=pushing)
    _names.last_pruned = bool(captured.get("pruned"))
    return captured["n"]


_names.last_pruned = False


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

    def test_a_push_prunes_after_the_run_so_backlog_cannot_accumulate_between_manual_runs(self):
        _names(["--summary"], pushing=True)
        self.assertTrue(_names.last_pruned)

    def test_a_commit_does_not_prune(self):
        _names(["--summary"])
        self.assertFalse(_names.last_pruned)

    def test_all_runs_both_gates(self):
        names = set(_names(["--all", "--summary"]))
        self.assertTrue(set(gate.LOCAL_SECTIONS) <= names)
        self.assertIn("layout", names)
