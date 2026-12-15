"""Gate scopes: content at commit, environment at push, and --local or --all for machine checks."""

import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from scripts.review import __main__ as gate
from scripts.review.core.config import REVIEW


def _run(argv: list[str], pushing: bool = False) -> tuple[list[str], bool]:
    """Section names a gate run selects, and whether it pruned afterwards."""
    captured: dict[str, object] = {}

    def record(names: list[str]) -> None:
        captured["n"] = names

    def prune() -> None:
        captured["pruned"] = True

    with (
        patch.object(gate, "run_and_report", lambda sections, summary: record([s.name for s in sections])),
        patch.object(gate, "_package_summary", lambda: {}),
        patch.object(gate, "_prune_after_run", prune),
        patch.object(gate, "write_timings", lambda: Path("timings.json")),
    ):
        gate.full_gate(argv, pushing=pushing)
    names = captured.get("n")
    return (names if isinstance(names, list) else []), bool(captured.get("pruned"))


def _names(argv: list[str], pushing: bool = False) -> list[str]:
    return _run(argv, pushing)[0]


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
        _names_out, pruned = _run(["--summary"], pushing=True)
        self.assertTrue(pruned)

    def test_a_commit_does_not_prune(self):
        _names_out, pruned = _run(["--summary"])
        self.assertFalse(pruned)

    def test_all_runs_both_gates(self):
        names = set(_names(["--all", "--summary"]))
        self.assertTrue(set(gate.LOCAL_SECTIONS) <= names)
        self.assertIn("layout", names)

    def test_a_generic_profile_drops_ai_sections_and_keeps_generic_text_checks(self):
        generic = replace(REVIEW, groups=frozenset({"generic"}))
        with patch.object(gate, "REVIEW", generic):
            names = set(_names(["--summary"]))
        self.assertNotIn("layout", names)
        self.assertNotIn("docs", names)
        self.assertIn("unslop", names)
        self.assertIn("technical writing", names)
        self.assertIn("line length", names)
