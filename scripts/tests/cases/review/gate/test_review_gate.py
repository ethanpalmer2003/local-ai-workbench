"""Gate scoping: an empty change set runs every section, a change runs only what it reaches.

one unpushed commit as the reuse tests script
it: sha, tree, changed paths
"""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import networkx


def _digraph(edges: dict[str, tuple[str, ...]]) -> networkx.DiGraph[str]:
    graph = networkx.DiGraph()
    graph.add_nodes_from(edges)
    graph.add_edges_from((name, target) for name, targets in edges.items() for target in targets)
    return graph


CommitSpec = tuple[str, str, list[str]]


class CommitReuseTests(unittest.TestCase):
    def _log(self, folder: Path, name: str = "1.json", **fields: object) -> None:
        row: dict[str, object] = {
            "stage": "commit",
            "tree": "abc",
            "changed": ["notes/TODO.md"],
            "sections": [{"section": "layout", "status": 0}, {"section": "docs", "status": 1}],
        }
        row.update(fields)
        (folder / name).write_text(json.dumps(row), encoding="utf-8")

    @staticmethod
    def _git_answer(commits: list[CommitSpec], head_tree: str = ""):
        def answer(*args: str, **_: object) -> str:
            if args[:2] == ("rev-list", "--reverse"):
                return "\n".join(sha for sha, _tree, _paths in commits)
            if args[0] == "rev-parse" and args[1] == "HEAD^{tree}":
                return head_tree or (commits[-1][1] if commits else "")
            if args[0] == "rev-parse" and args[1].endswith("^{tree}"):
                return next((tree for sha, tree, _paths in commits if f"{sha}^{{tree}}" == args[1]), "")
            if args[0] == "rev-parse" and args[1].endswith("^"):
                return "parent"
            if args[0] == "diff":
                return "\n".join(next((paths for sha, _tree, paths in commits if sha == args[-1]), []))
            return ""

        return answer

    def _sections(
        self,
        folder: Path,
        changed: list[str],
        commits: list[CommitSpec],
        uncommitted: tuple[str, ...] = (),
        head_tree: str = "",
    ) -> set[str]:
        from scripts.review.core import reuse

        with (
            patch.object(reuse.file_sets, "changed_since_head", return_value=list(uncommitted)),
            patch.object(reuse.file_sets, "git_text_or_none", side_effect=self._git_answer(commits, head_tree)),
        ):
            return reuse.committed_sections(changed, folder)

    def test_a_green_commit_run_is_reused_for_the_same_tree_and_set(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder)
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits), {"layout"})

    def test_an_uncommitted_edit_is_not_reused(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder)
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits, uncommitted=("notes/OTHER.md",)), set())

    def test_a_different_tree_is_not_reused(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder, name="1.json", tree="def")
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits), set())

    def test_the_same_tree_reuses_after_an_amend_path_change(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder, changed=["notes/OTHER.md"])
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits), {"layout"})

    def test_two_unpushed_commits_compose_and_later_paths_invalidate(self):
        """the Python commit reaches duplicates and layout, so only spelling survives from the first.

        commit, and local state is never
        carried to push.
        """
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(
                folder,
                name="1.json",
                tree="t1",
                changed=["notes/a.md"],
                sections=[
                    {"section": "spelling", "status": 0},
                    {"section": "duplicates", "status": 0},
                    {"section": "layout", "status": 0},
                ],
            )
            self._log(
                folder,
                name="2.json",
                tree="t2",
                changed=["scripts/b.py"],
                sections=[
                    {"section": "lint", "status": 0},
                    {"section": "layout", "status": 0},
                    {"section": "local state", "status": 0},
                ],
            )
            commits = [("c1", "t1", ["notes/a.md"]), ("c2", "t2", ["scripts/b.py"])]
            self.assertEqual(
                self._sections(folder, ["notes/a.md", "scripts/b.py"], commits), {"spelling", "lint", "layout"}
            )

    def test_a_commit_without_a_record_contributes_nothing_but_still_invalidates(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(
                folder,
                tree="t1",
                changed=["notes/a.md"],
                sections=[{"section": "spelling", "status": 0}, {"section": "layout", "status": 0}],
            )
            commits = [("c1", "t1", ["notes/a.md"]), ("c2", "t2", ["scripts/b.py"])]
            self.assertEqual(self._sections(folder, ["notes/a.md", "scripts/b.py"], commits), {"spelling"})

    def test_without_an_upstream_range_the_exact_match_still_applies(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder, sections=[{"section": "layout", "status": 0}, {"section": "local state", "status": 0}])
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], [], head_tree="abc"), {"layout"})

    def test_a_newer_push_record_does_not_shadow_the_commit_record(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self._log(folder, name="1.json")
            self._log(folder, name="2.json", stage="push")
            commits = [("c1", "abc", ["notes/TODO.md"])]
            self.assertEqual(self._sections(folder, ["notes/TODO.md"], commits), {"layout"})


class GateScopeTests(unittest.TestCase):
    def test_a_batch_rename_needs_only_the_tree_wide_sections(self):
        """a personal name may ride in any file type, so the privacy scan never narrows to Python."""
        from scripts.review.__main__ import touched_sections

        self.assertEqual(
            touched_sections(["bat/windows/checks/test_full.bat"]),
            {
                "layout",
                "docs",
                "platform boundaries",
                "single-owner tokens",
                "private data",
                "package markers",
                "overlay access",
                "unslop",
                "technical writing",
            },
        )

    def test_a_python_edit_adds_the_code_sections(self):
        from scripts.review.__main__ import touched_sections

        sections = touched_sections(["scripts/tools/example.py"])
        self.assertTrue(
            {"layout", "docs", "lint", "types", "dead code", "general specific", "test coupling"} <= sections
        )
        self.assertNotIn("spelling", sections)

    def test_a_markdown_edit_adds_the_docs_audits(self):
        from scripts.review.__main__ import touched_sections

        sections = touched_sections(["notes/TODO.md"])
        self.assertTrue({"general specific", "uncited numbers"} <= sections)

    def test_dead_code_reads_a_deleted_module_in_the_change_set(self):
        from scripts.review import __main__ as gate

        self.assertEqual(gate.dead_code_targets(["scripts/gone.py", "notes/TODO.md"]), ["scripts/gone.py"])

    def test_the_dead_code_section_is_handed_deleted_paths(self):
        """dead code is a push-stage section, so only a push hands it the change set."""
        from scripts.review import __main__ as gate
        from scripts.review.checks import dead_code

        with (
            contextlib.redirect_stdout(StringIO()),
            patch.object(gate, "run_and_report") as runner,
            patch.object(gate, "write_timings", return_value=Path("log")),
            patch.object(gate, "_prune_after_run"),
            patch.object(gate, "report_sections", return_value=0),
        ):
            gate.touched_gate([], ["scripts/gone.py", "scripts/live.py"], pushing=True)
        sections = runner.call_args.args[0]
        dead = next(section for section in sections if section.name == "dead code")
        with patch.object(dead_code, "scoped", return_value=0) as scan:
            dead.run()
        scan.assert_called_once_with(["scripts/gone.py", "scripts/live.py"], data_changed=False)

    def test_a_commit_defers_the_slow_sections_and_says_so(self):
        from scripts.review import __main__ as gate

        printed = StringIO()
        with (
            contextlib.redirect_stdout(printed),
            patch.object(gate, "run_and_report"),
            patch.object(gate, "write_timings", return_value=Path("log")),
            patch.object(gate, "_prune_after_run"),
            patch.object(gate, "report_sections", return_value=0),
        ):
            gate.touched_gate([], ["scripts/a.py"])
        self.assertIn("[DEFER] to push: dead code, types", printed.getvalue())

    def test_a_dependency_change_keeps_the_environment_sections_for_push(self):
        from scripts.review import __main__ as gate

        printed = StringIO()
        with (
            contextlib.redirect_stdout(printed),
            patch.object(gate, "run_and_report") as runner,
            patch.object(gate, "write_timings", return_value=Path("log")),
            patch.object(gate, "_prune_after_run"),
            patch.object(gate, "report_sections", return_value=0),
        ):
            gate.touched_gate([], ["uv.lock"], pushing=True)
        names = {section.name for section in runner.call_args.args[0]}
        self.assertTrue(names >= gate.ENV_SECTIONS)

    def test_a_push_runs_the_slow_sections_and_defers_nothing(self):
        """both push-only sections are here, and so is the environment."""
        from scripts.review import __main__ as gate

        printed = StringIO()
        with (
            contextlib.redirect_stdout(printed),
            patch.object(gate, "run_and_report") as runner,
            patch.object(gate, "write_timings", return_value=Path("log")),
            patch.object(gate, "_prune_after_run"),
            patch.object(gate, "report_sections", return_value=0),
        ):
            gate.touched_gate([], ["scripts/a.py"], pushing=True)
        self.assertNotIn("[DEFER]", printed.getvalue())
        names = {section.name for section in runner.call_args.args[0]}
        self.assertEqual(names & gate.PUSH_ONLY_SECTIONS, {"dead code", "types"})
        self.assertTrue(names >= gate.ENV_SECTIONS)

    def test_a_data_edit_runs_the_orphan_half_but_a_code_edit_does_not(self):
        from scripts.review.__main__ import touched_sections

        self.assertIn("dead code", touched_sections(["scripts/config/shared/deferred.yaml"]))
        self.assertIn("dead code", touched_sections(["scripts/a.py"]))

    def test_a_markdown_edit_adds_the_prose_sections_without_code_ones(self):
        from scripts.review.__main__ import touched_sections

        sections = touched_sections(["notes/TODO.md"])
        self.assertTrue({"docs", "typography", "spelling", "technical writing"} <= sections)
        self.assertNotIn("lint", sections)

    def test_git_output_is_decoded_as_text_whatever_the_console_codec(self):
        from scripts.shared import file_sets

        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout=b"caf\x81 line\n", stderr=b"")
        with patch.object(file_sets.subprocess, "run", return_value=completed):
            self.assertEqual(file_sets.git_text("show", "scripts/a.py"), "caf\ufffd line\n")

    def test_the_change_set_covers_the_working_tree_and_unpushed_commits(self):
        from scripts.shared import file_sets

        def git_text(*args: str, **_: object) -> str:
            if args[0] == "status":
                return "R  bat/tests/a.bat -> bat/checks/a.bat\n M notes/TODO.md\n"
            return "scripts/tools/older.py\n"

        with patch.object(file_sets, "git_text", side_effect=git_text):
            self.assertEqual(
                file_sets.changed_since_upstream(),
                ["bat/checks/a.bat", "bat/tests/a.bat", "notes/TODO.md", "scripts/tools/older.py"],
            )

    def test_an_empty_change_set_checks_nothing(self):
        from scripts.review import __main__ as gate

        with (
            patch.object(gate, "changed_since_upstream", return_value=[]),
            patch.object(gate, "full_gate", return_value=0) as full,
            patch.object(gate, "touched_gate") as touched,
        ):
            gate.main([])
        full.assert_not_called()
        touched.assert_not_called()

    def test_a_normal_push_skips_without_reading_changes(self):
        from scripts.review import __main__ as gate

        with (
            patch.object(gate.push_schedule, "hook_due", return_value=False),
            patch.object(gate, "changed_since_upstream") as changed,
            patch.object(gate, "full_gate") as full,
            patch.object(gate, "touched_gate") as touched,
        ):
            self.assertEqual(gate.main(["--push"]), 0)
        changed.assert_not_called()
        full.assert_not_called()
        touched.assert_not_called()

    def test_a_branch_without_an_upstream_runs_everything(self):
        from scripts.review import __main__ as gate
        from scripts.shared.file_sets import NoUpstreamError

        buffer = io.StringIO()
        with (
            patch.object(gate, "changed_since_upstream", side_effect=NoUpstreamError),
            patch.object(gate, "full_gate", return_value=0) as full,
            contextlib.redirect_stdout(buffer),
        ):
            gate.main([])
        full.assert_called_once_with([], pushing=False)
        self.assertIn("no upstream ref", buffer.getvalue())

    def test_a_change_runs_only_the_touched_sections(self):
        from scripts.review import __main__ as gate

        with (
            patch.object(gate, "changed_since_upstream", return_value=["notes/TODO.md"]),
            patch.object(gate, "full_gate") as full,
            patch.object(gate, "touched_gate", return_value=0) as touched,
        ):
            gate.main([])
        touched.assert_called_once()
        full.assert_not_called()

    def test_a_commit_reads_the_index_only(self):
        from scripts.review import __main__ as gate

        with (
            patch.object(gate, "staged_since_head", return_value=["scripts/shared/consent.py"]) as staged,
            patch.object(gate, "changed_since_upstream") as upstream,
            patch.object(gate, "touched_gate", return_value=0) as touched,
            patch.object(gate, "full_gate"),
        ):
            self.assertEqual(gate.main(["--commit"]), 0)
        upstream.assert_not_called()
        staged.assert_called_once_with()
        touched.assert_called_once_with([], ["scripts/shared/consent.py"], pushing=False, reuse=None)

    def test_the_staged_change_set_reads_the_index_not_the_working_tree(self):
        """the index against `HEAD`, with renames split so a deletion is still visible."""
        from scripts.shared import file_sets

        calls: list[tuple[str, ...]] = []

        def git_text(*args: str, **_: object) -> str:
            calls.append(args)
            return "scripts/live.py\nscripts/added.py\nscripts/gone.py\n"

        with patch.object(file_sets, "git_text", side_effect=git_text):
            self.assertEqual(file_sets.staged_since_head(), ["scripts/added.py", "scripts/gone.py", "scripts/live.py"])
        self.assertEqual(calls, [("diff", "--cached", "--name-only", "--no-renames")])

    def test_the_uncommitted_change_set_ignores_unpushed_commits(self):
        from scripts.shared import file_sets

        calls: list[str] = []

        def git_text(*args: str, **_: object) -> str:
            calls.append(args[0])
            return " M notes/TODO.md\n"

        with patch.object(file_sets, "git_text", side_effect=git_text):
            self.assertEqual(file_sets.changed_since_head(), ["notes/TODO.md"])
        self.assertEqual(calls, ["status"])

    def test_all_runs_every_section_whatever_changed(self):
        from scripts.review import __main__ as gate

        with (
            patch.object(gate, "changed_since_upstream", return_value=["notes/TODO.md"]),
            patch.object(gate, "full_gate", return_value=0) as full,
            patch.object(gate, "touched_gate") as touched,
        ):
            gate.main(["--all"])
        full.assert_called_once()
        touched.assert_not_called()

    def test_a_failing_run_names_the_sections_that_failed(self):
        from scripts.review import __main__ as gate

        saved = list(gate.TIMES)
        gate.TIMES[:] = [
            {"section": "types", "seconds": 11.0, "status": 1},
            {"section": "formatting", "seconds": 0.4, "status": 2},
            {"section": "lint", "seconds": 0.3, "status": 0},
        ]
        try:
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(gate.report_sections(), 1)
        finally:
            gate.TIMES[:] = saved
        self.assertIn("[FAIL] 2 section(s) failed: types, formatting", output.getvalue())

    def test_a_passing_run_says_so(self):
        from scripts.review import __main__ as gate

        saved = list(gate.TIMES)
        gate.TIMES[:] = [{"section": "lint", "seconds": 0.3, "status": 0}]
        try:
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(gate.report_sections(), 0)
        finally:
            gate.TIMES[:] = saved
        self.assertIn("[OK] every section passed", output.getvalue())

    def test_sections_over_the_slow_floor_are_named_slowest_first(self):
        from scripts.review import __main__ as gate

        saved = list(gate.TIMES)
        gate.TIMES[:] = [
            {"section": "layout", "seconds": 2.6, "status": 0},
            {"section": "docs", "seconds": 1.2, "status": 0},
            {"section": "types", "seconds": 4.1, "status": 0},
        ]
        try:
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(gate.report_sections(), 0)
        finally:
            gate.TIMES[:] = saved
        text = output.getvalue()
        self.assertIn("slow: types 4.1s, layout 2.6s", text)
        self.assertNotIn("docs 1.2s", text)

    def test_a_run_under_the_slow_floor_prints_no_slow_line(self):
        from scripts.review import __main__ as gate

        saved = list(gate.TIMES)
        gate.TIMES[:] = [{"section": "lint", "seconds": 0.3, "status": 0}]
        try:
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(gate.report_sections(), 0)
        finally:
            gate.TIMES[:] = saved
        self.assertNotIn("slow:", output.getvalue())

    def test_a_skipped_section_is_passing_but_not_named_clean(self):
        from scripts.review import __main__ as gate

        saved = list(gate.TIMES)
        gate.TIMES[:] = [
            {"section": "lint", "seconds": 0.3, "status": 0},
            {"section": "private data", "seconds": 0.1, "status": 0},
        ]
        try:
            with redirect_stdout(StringIO()) as output:
                result = gate.report_sections(
                    {"lint": "", "private data": "[SKIP] no local overlay on this machine, so nothing was screened\n"}
                )
        finally:
            gate.TIMES[:] = saved
        text = output.getvalue()
        self.assertEqual(result, 0)
        self.assertIn("clean: lint", text)
        self.assertNotIn("private data", text)

    def test_the_summary_names_each_section_its_verdict_and_the_totals(self):
        from scripts.review import __main__ as gate

        saved = list(gate.TIMES)
        gate.TIMES[:] = [
            {"section": "lint", "seconds": 0.2, "status": 0},
            {"section": "types", "seconds": 9.4, "status": 1},
        ]
        printed = {"lint": "All checks passed!\n[OK] Lint clean\n", "types": "c:/x.py:1: error\n[FAIL] 1 error\n"}
        from scripts.review.core.sections import _print_summary

        try:
            with redirect_stdout(StringIO()) as output:
                _print_summary(printed)
        finally:
            gate.TIMES[:] = saved
        self.assertIn("Lint clean", output.getvalue())
        self.assertIn("FAIL", output.getvalue())
        self.assertIn("2 section(s)", output.getvalue())
        self.assertIn("1 failed", output.getvalue())

    def test_a_verdict_line_falls_back_to_the_last_line_it_has(self):
        from scripts.shared.section_output import verdict_line

        self.assertEqual(verdict_line("noise\n[OK] Layout: 3 files, 0 issues\n"), "Layout: 3 files, 0 issues")
        self.assertEqual(verdict_line("first\nlast line\n"), "last line")
        self.assertEqual(verdict_line(""), "")

    def test_scoped_types_check_only_the_change_and_its_importers(self):
        from scripts.review import __main__ as gate

        edges = _digraph({"scripts.a": (), "scripts.b": ("scripts.a",), "scripts.c": ("scripts.b",), "scripts.z": ()})
        completed = subprocess.CompletedProcess(args=[], returncode=0)
        with (
            patch.object(gate, "import_graph", return_value=edges),
            patch.object(gate, "git_module_files", return_value={name: Path(name) for name in edges}),
            patch.object(gate, "module_paths", side_effect=lambda modules: sorted(f"{name}.py" for name in modules)),
            patch.object(gate.subprocess, "run", return_value=completed) as run,
        ):
            self.assertEqual(gate.scoped_type_check(["scripts/a.py"]), 0)
        self.assertEqual(sorted(run.call_args.args[0][-2:]), ["scripts.a.py", "scripts.b.py"])

    def test_scoped_types_run_the_whole_project_when_the_reach_is_wide(self):
        from scripts.review import __main__ as gate

        edges = _digraph({"scripts.a": (), **{f"scripts.m{index}": ("scripts.a",) for index in range(5)}})
        with (
            patch.object(gate, "import_graph", return_value=edges),
            patch.object(gate, "git_module_files", return_value={name: Path(name) for name in edges}),
            patch.object(gate, "type_check", return_value=0) as full,
        ):
            self.assertEqual(gate.scoped_type_check(["scripts/a.py"]), 0)
        full.assert_called_once_with()

    def test_a_section_reads_its_arguments_or_the_whole_tree(self):
        from scripts.config import project_config as project_cfg
        from scripts.review.core import sources

        with patch.object(sources, "maintained_files", return_value=[Path("scripts/tests/a.py")]):
            self.assertEqual(sources.check_targets([], (".py",)), [Path("scripts/tests/a.py")])
        self.assertEqual(sources.check_targets(["notes/TODO.md"], (".py",)), [project_cfg.BASE_DIR / "notes/TODO.md"])

    def test_the_privacy_section_screens_the_whole_tree_when_no_path_arrived(self):
        from scripts.review import __main__ as gate
        from scripts.review.audit import private_scan

        with patch.object(private_scan, "run_private_audit", return_value=0) as scan:
            self.assertEqual(gate.privacy_check([]), 0)
        scan.assert_called_once_with([])

    def test_the_privacy_section_carries_the_overlay_verdict(self):
        from scripts.review import __main__ as gate
        from scripts.review.audit import private_scan

        with patch.object(private_scan, "run_private_audit", return_value=1) as scan:
            self.assertEqual(gate.privacy_check(["scripts/tests/a.py"]), 1)
        scan.assert_called_once_with(["scripts/tests/a.py"])

    def test_without_an_overlay_the_privacy_section_reports_a_skip(self):
        from scripts.review.audit import private_scan

        with (
            patch.object(private_scan.local_overlay, "private_audit_script", return_value=Path("absent") / "audit.py"),
            patch.object(private_scan.subprocess, "run") as run,
            redirect_stdout(StringIO()) as output,
        ):
            self.assertEqual(private_scan.run_private_audit([]), 0)
        run.assert_not_called()
        self.assertIn("[SKIP]", output.getvalue())

    def test_the_privacy_section_runs_the_overlay_script_in_the_repository(self):
        from scripts.review.audit import private_scan

        with (
            patch.object(private_scan.local_overlay, "private_audit_script", return_value=Path(private_scan.__file__)),
            patch.object(private_scan.subprocess, "run") as run,
        ):
            run.return_value.returncode = 0
            self.assertEqual(private_scan.run_private_audit(["notes/TODO.md"]), 0)
        command = run.call_args.args[0]
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(command[-1], "notes/TODO.md")
        self.assertEqual(run.call_args.kwargs["cwd"], private_scan.project_cfg.BASE_DIR)
        self.assertIn(str(private_scan.project_cfg.BASE_DIR), run.call_args.kwargs["env"]["PYTHONPATH"])

    def test_a_prose_only_full_push_runs_the_touched_sections(self):
        from scripts.review import __main__ as gate

        with (
            patch.object(gate, "changed_since_upstream", return_value=["notes/TODO.md"]),
            patch.object(gate, "committed_sections", return_value=set()),
            patch.object(gate, "touched_gate", return_value=0) as touched,
            patch.object(gate, "full_gate") as full,
        ):
            self.assertEqual(gate.main(["--all", "--push"]), 0)
        touched.assert_called_once_with(["--all"], ["notes/TODO.md"], pushing=True, reuse=set())
        full.assert_not_called()

    def test_a_due_push_runs_the_full_gate(self):
        from scripts.review import __main__ as gate

        with (
            patch.object(gate.push_schedule, "hook_due", return_value=True),
            patch.object(gate, "changed_since_upstream") as changed,
            patch.object(gate, "committed_sections") as reuse,
            patch.object(gate, "touched_gate") as touched,
            patch.object(gate, "full_gate", return_value=0) as full,
        ):
            self.assertEqual(gate.main(["--push"]), 0)
        full.assert_called_once_with([], pushing=True, changed=None)
        changed.assert_not_called()
        reuse.assert_not_called()
        touched.assert_not_called()

    def test_a_full_push_keeps_the_composed_reuse_when_explicitly_asked(self):
        from scripts.review import __main__ as gate

        with (
            patch.object(gate, "changed_since_upstream", return_value=["scripts/shared/consent.py"]),
            patch.object(gate, "committed_sections", return_value={"spelling", "layout"}) as reuse,
            patch.object(gate, "touched_gate") as touched,
            patch.object(gate, "full_gate", return_value=0) as full,
        ):
            self.assertEqual(gate.main(["--all", "--push"]), 0)
        reuse.assert_called_once_with(["scripts/shared/consent.py"])
        full.assert_called_once_with(
            ["--all"], reuse={"spelling", "layout"}, pushing=True, changed=["scripts/shared/consent.py"]
        )
        touched.assert_not_called()

    def test_a_push_with_a_change_set_scopes_types_dead_code_inventory_and_privacy_to_the_range(self):
        from scripts.review import __main__ as gate
        from scripts.review.checks import dead_code

        captured: dict[str, list[gate.Section]] = {}

        def run_and_report(sections, _summary):
            captured["sections"] = sections

        with (
            patch.object(gate, "run_and_report", side_effect=run_and_report),
            patch.object(gate, "_package_summary", return_value={}),
            patch.object(gate, "_prune_after_run"),
            patch.object(gate, "write_timings", return_value=Path("timings.json")),
            patch.object(gate, "scoped_type_check", return_value=0) as scoped_types,
            patch.object(gate, "type_check", return_value=0) as full_types,
            patch.object(dead_code, "scoped", return_value=0) as scoped_dead,
            patch.object(dead_code, "main", return_value=0) as full_dead,
            patch.object(gate, "inventory_check", return_value=0) as inventory,
            patch.object(gate, "privacy_check", return_value=0) as privacy,
        ):
            gate.full_gate(["--summary"], pushing=True, changed=["scripts/review/core/reuse.py", "notes/TODO.md"])
            by_name = {section.name: section for section in captured["sections"]}
            by_name["types"].run()
            scoped_types.assert_called_once_with(["scripts/review/core/reuse.py"])
            full_types.assert_not_called()
            by_name["dead code"].run()
            scoped_dead.assert_called_once_with(["scripts/review/core/reuse.py"], data_changed=False)
            full_dead.assert_not_called()
            by_name["inventory"].run()
            inventory.assert_called_once_with({}, ["scripts/review/core/reuse.py"])
            by_name["private data"].run()
            privacy.assert_called_once_with(["scripts/review/core/reuse.py", "notes/TODO.md"])

    def test_formatting_targets_the_change_and_drops_a_deleted_file(self):
        from scripts.review.tools import format_py

        live = "scripts/review/tools/format_py.py"
        with patch.object(format_py, "changed_since_upstream", return_value=["notes/TODO.md", live]):
            self.assertEqual(format_py.python_targets(False), [live])
        with patch.object(format_py, "changed_since_upstream", return_value=["scripts/gone.py"]):
            self.assertEqual(format_py.python_targets(False), ["."])
        with patch.object(format_py, "changed_since_upstream", return_value=["notes/TODO.md"]):
            self.assertEqual(format_py.python_targets(False), ["."])
        self.assertEqual(format_py.python_targets(True), ["."])

    def test_staged_formatter_fixes_restages_and_regenerates_pages(self):
        from scripts.review.registries import navigation
        from scripts.review.tools import format_staged

        with (
            patch.object(format_staged, "_staged", side_effect=[["a.py"], ["a.py", "notes.md"]]),
            patch.object(format_staged, "_codespell", return_value="codespell"),
            patch.object(format_staged.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run,
            patch.object(format_staged, "write_pages") as write_pages,
            patch.object(format_staged, "BAT_PAGE", navigation.BAT_PAGE),
            patch.object(format_staged, "TEST_PAGE", navigation.TEST_PAGE),
            patch.object(format_staged, "CHECK_PAGE", navigation.CHECK_PAGE),
        ):
            self.assertEqual(format_staged.main(), 0)
        write_pages.assert_called_once_with()
        self.assertTrue(any("ruff" in call.args[0] for call in run.call_args_list))
        restage = run.call_args_list[-1].args[0]
        self.assertEqual(restage[:3], ["git", "add", "--"])
        self.assertIn("a.py", restage)
        self.assertIn("notes.md", restage)


if __name__ == "__main__":
    unittest.main()
