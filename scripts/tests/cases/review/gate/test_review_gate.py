"""Gate scoping: an empty change set runs every section, a change runs only what it reaches.

one unpushed commit as the reuse tests script
it: sha, tree, changed paths
"""

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any


def _touched_with_sections(gate, changed, *, pushing: bool = False):
    printed = StringIO()
    captured: list[list[Any]] = []
    seams = gate.GateSeams(
        run_and_report=lambda sections, _summary, _verbose: captured.append(sections) or {},
        write_timings=lambda: Path("log"),
        report_sections=lambda _printed: 0,
    )
    with contextlib.redirect_stdout(printed):
        gate._touched_gate([], changed, pushing=pushing, seams=seams)
    return printed.getvalue(), captured


def _report_with_times(gate, rows, printed=None):
    saved = list(gate.TIMES)
    gate.TIMES[:] = rows
    try:
        with redirect_stdout(StringIO()) as output:
            status = gate.report_sections(printed)
    finally:
        gate.TIMES[:] = saved
    return status, output.getvalue()


def _entry_recorders():
    reuse_calls = []
    touched_calls = []
    full_calls = []

    def full(*args: object, **kwargs: object) -> int:
        full_calls.append((args, kwargs))
        return 0

    return reuse_calls, touched_calls, full_calls, full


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
                "mirror audit",
                "cohesion",
                "model references",
                "model sync",
                "message durability",
                "version pins",
                "overlay access",
                "unslop",
                "technical writing",
            },
        )

    def test_a_python_edit_adds_the_code_sections(self):
        from scripts.review.__main__ import touched_sections

        sections = touched_sections(["scripts/tools/example.py"])
        self.assertTrue(
            {
                "layout",
                "docs",
                "lint",
                "types",
                "dead code",
                "general specific",
                "specific regressions",
                "test coupling",
                "test duplicates",
            }
            <= sections
        )
        self.assertNotIn("spelling", sections)

    def test_a_python_edit_runs_the_import_floor_check(self):
        from scripts.review.__main__ import touched_sections

        self.assertIn("import floors", touched_sections(["scripts/tools/example.py"]))

    def test_a_markdown_edit_adds_the_docs_audits(self):
        from scripts.review.__main__ import touched_sections

        sections = touched_sections(["notes/TODO.md"])
        self.assertTrue({"general specific", "uncited numbers"} <= sections)

    def test_dead_code_reads_a_deleted_module_in_the_change_set(self):
        from scripts.review import __main__ as gate

        self.assertEqual(gate._dead_code_targets(["scripts/gone.py", "notes/TODO.md"]), ["scripts/gone.py"])

    def test_the_dead_code_section_is_handed_deleted_paths(self):
        """dead code is a periodic full section, so the full push hands it the change set."""
        from scripts.review import __main__ as gate

        captured: list[list[gate.Section]] = []
        scans: list[tuple[list[str], bool]] = []

        def scan(paths: list[str], *, data_changed: bool = False) -> int:
            scans.append((paths, data_changed))
            return 0

        seams = gate.GateSeams(
            run_and_report=lambda sections, _summary, _verbose: captured.append(sections) or {},
            write_timings=lambda: Path("log"),
            report_sections=lambda _printed: 0,
            dead_code_scoped=scan,
        )
        with contextlib.redirect_stdout(StringIO()):
            gate._full_gate(
                [],
                pushing=True,
                changed=["scripts/gone.py", "scripts/live.py"],
                report=lambda sections, _summary, _verbose: captured.append(sections) or {},
                package_summary=lambda: {},
                prune=lambda: None,
                timings=lambda: Path("log"),
                seams=seams,
            )
        dead = next(section for section in captured[0] if section.name == "dead code")
        dead.run()
        self.assertEqual(scans, [(["scripts/gone.py", "scripts/live.py"], False)])

    def test_a_commit_defers_the_slow_sections_and_says_so(self):
        from scripts.review import __main__ as gate

        output, _captured = _touched_with_sections(gate, ["scripts/a.py"])
        self.assertIn("[DEFER] to push: cohesion, hardcoded paths, option sprawl, taxonomy, types", output)
        self.assertIn(
            "[PERIODIC] full push only: dead code, inventory, one way, output, prose economy, visibility", output
        )

    def test_advisories_are_only_touched_by_dependency_files(self):
        from scripts.review.__main__ import touched_sections

        self.assertNotIn("advisories", touched_sections(["scripts/a.py"]))
        self.assertIn("advisories", touched_sections(["pyproject.toml"]))
        self.assertIn("advisories", touched_sections(["uv.lock"]))

    def test_a_scoped_run_omits_periodic_whole_tree_sections(self):
        from scripts.review import __main__ as gate

        _output, captured = _touched_with_sections(gate, ["scripts/a.py"])
        names = {section.name for section in captured[0]}
        self.assertTrue(names.isdisjoint(gate.PERIODIC_SECTIONS))

    def test_a_dependency_change_keeps_the_environment_sections_for_push(self):
        from scripts.review import __main__ as gate

        _output, captured = _touched_with_sections(gate, ["uv.lock"], pushing=True)
        names = {section.name for section in captured[0]}
        self.assertTrue(names >= gate.ENV_SECTIONS - gate.PERIODIC_SECTIONS)

    def test_a_push_runs_the_slow_sections_and_defers_nothing(self):
        """both push-only sections are here, and so is the environment."""
        from scripts.review import __main__ as gate

        output, captured = _touched_with_sections(gate, ["scripts/a.py"], pushing=True)
        self.assertNotIn("[DEFER]", output)
        names = {section.name for section in captured[0]}
        self.assertEqual(names & gate.PUSH_ONLY_SECTIONS, gate.PUSH_ONLY_SECTIONS)
        self.assertTrue(names >= gate.ENV_SECTIONS - gate.PERIODIC_SECTIONS)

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
        self.assertEqual(
            file_sets.git_text("show", "scripts/a.py", run=lambda *_args, **_kwargs: completed), "caf\ufffd line\n"
        )

    def test_the_change_set_covers_the_working_tree_and_unpushed_commits(self):
        from scripts.shared import file_sets

        def git_text(*args: str, **_: object) -> str:
            if args[0] == "status":
                return "R  bat/tests/a.bat -> bat/checks/a.bat\n M notes/TODO.md\n"
            return "scripts/tools/older.py\n"

        self.assertEqual(
            file_sets.changed_since_upstream(git=git_text),
            ["bat/checks/a.bat", "bat/tests/a.bat", "notes/TODO.md", "scripts/tools/older.py"],
        )

    def test_an_empty_change_set_checks_nothing(self):
        from scripts.review import __main__ as gate

        full_calls: list[object] = []
        touched_calls: list[object] = []
        seams = gate.EntrySeams(
            changed=lambda: [],
            full=lambda *_args, **_kwargs: full_calls.append(_args) or 0,
            touched=lambda *_args, **_kwargs: touched_calls.append(_args) or 0,
        )
        gate.main([], seams=seams)
        self.assertEqual(full_calls, [])
        self.assertEqual(touched_calls, [])

    def test_a_normal_push_runs_the_scoped_gate(self):
        from scripts.review import __main__ as gate

        due: list[str] = []
        reached: list[str] = []
        seams = gate.EntrySeams(
            hook_due=lambda label, *_args, **_kwargs: due.append(label) or False,
            changed=lambda: ["scripts/shared/io/changes.py"],
            committed=lambda _changed: set(),
            full=lambda *_args, **_kwargs: reached.append("full") or 0,
            touched=lambda *_args, **_kwargs: reached.append("touched") or 0,
        )
        self.assertEqual(gate.main(["--push"], seams=seams), 0)
        self.assertEqual(due, ["full review gate"])
        self.assertEqual(reached, ["touched"])

    def test_a_branch_without_an_upstream_runs_everything(self):
        from scripts.review import __main__ as gate
        from scripts.shared.file_sets import NoUpstreamError

        calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

        def missing() -> list[str]:
            raise NoUpstreamError

        def full(*args: object, **kwargs: object) -> int:
            calls.append((args, kwargs))
            return 0

        buffer = io.StringIO()
        seams = gate.EntrySeams(changed=missing, full=full)
        with contextlib.redirect_stdout(buffer):
            gate.main([], seams=seams)
        self.assertEqual(calls, [(([],), {"pushing": False})])
        self.assertIn("no upstream ref", buffer.getvalue())

    def test_a_change_runs_only_the_touched_sections(self):
        from scripts.review import __main__ as gate

        full_calls: list[object] = []
        touched_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

        def touched(*args: object, **kwargs: object) -> int:
            touched_calls.append((args, kwargs))
            return 0

        seams = gate.EntrySeams(
            changed=lambda: ["notes/TODO.md"],
            full=lambda *_args, **_kwargs: full_calls.append(True) or 0,
            touched=touched,
        )
        gate.main([], seams=seams)
        self.assertEqual(len(touched_calls), 1)
        self.assertEqual(full_calls, [])

    def test_a_commit_reads_the_index_only(self):
        from scripts.review import __main__ as gate

        upstream_calls: list[bool] = []
        staged: list[bool] = []
        touched_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

        def read_staged() -> list[str]:
            staged.append(True)
            return ["scripts/shared/consent.py"]

        def touched(*args: object, **kwargs: object) -> int:
            touched_calls.append((args, kwargs))
            return 0

        seams = gate.EntrySeams(
            staged=read_staged,
            changed=lambda: upstream_calls.append(True) or [],
            touched=touched,
            retry=lambda _changed: set(),
            full=lambda *_args, **_kwargs: 0,
        )
        self.assertEqual(gate.main(["--commit"], seams=seams), 0)
        self.assertEqual(upstream_calls, [])
        self.assertEqual(staged, [True])
        self.assertEqual(touched_calls, [(([], ["scripts/shared/consent.py"]), {"pushing": False, "reuse": None})])

    def test_the_staged_change_set_reads_the_index_not_the_working_tree(self):
        """the index against `HEAD`, with renames split so a deletion is still visible."""
        from scripts.shared import file_sets

        calls: list[tuple[str, ...]] = []

        def git_text(*args: str, **_: object) -> str:
            calls.append(args)
            return "scripts/live.py\nscripts/added.py\nscripts/gone.py\n"

        self.assertEqual(
            file_sets.staged_since_head(git=git_text), ["scripts/added.py", "scripts/gone.py", "scripts/live.py"]
        )
        self.assertEqual(calls, [("diff", "--cached", "--name-only", "--no-renames")])

    def test_the_uncommitted_change_set_ignores_unpushed_commits(self):
        from scripts.shared import file_sets

        calls: list[str] = []

        def git_text(*args: str, **_: object) -> str:
            calls.append(args[0])
            return " M notes/TODO.md\n"

        self.assertEqual(file_sets.changed_since_head(git=git_text), ["notes/TODO.md"])
        self.assertEqual(calls, ["status"])

    def test_all_runs_every_section_whatever_changed(self):
        from scripts.review import __main__ as gate

        full_calls: list[bool] = []
        touched_calls: list[bool] = []
        seams = gate.EntrySeams(
            changed=lambda: ["notes/TODO.md"],
            full=lambda *_args, **_kwargs: full_calls.append(True) or 0,
            touched=lambda *_args, **_kwargs: touched_calls.append(True) or 0,
        )
        gate.main(["--all"], seams=seams)
        self.assertEqual(full_calls, [True])
        self.assertEqual(touched_calls, [])

    def test_a_failing_run_names_the_sections_that_failed(self):
        from scripts.review import __main__ as gate

        status, text = _report_with_times(
            gate,
            [
                {"section": "types", "seconds": 11.0, "status": 1},
                {"section": "formatting", "seconds": 0.4, "status": 2},
                {"section": "lint", "seconds": 0.3, "status": 0},
            ],
        )
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] 2 section(s) failed: types, formatting", text)

    def test_a_passing_run_says_so(self):
        from scripts.review import __main__ as gate

        status, text = _report_with_times(gate, [{"section": "lint", "seconds": 0.3, "status": 0}])
        self.assertEqual(status, 0)
        self.assertIn("[OK] every section passed", text)

    def test_sections_over_the_slow_floor_are_named_slowest_first(self):
        from scripts.review import __main__ as gate

        status, text = _report_with_times(
            gate,
            [
                {"section": "layout", "seconds": 2.6, "status": 0},
                {"section": "docs", "seconds": 1.2, "status": 0},
                {"section": "types", "seconds": 4.1, "status": 0},
            ],
        )
        self.assertEqual(status, 0)
        self.assertIn("slow: types 4.1s, layout 2.6s", text)
        self.assertNotIn("docs 1.2s", text)

    def test_a_run_under_the_slow_floor_prints_no_slow_line(self):
        from scripts.review import __main__ as gate

        status, text = _report_with_times(gate, [{"section": "lint", "seconds": 0.3, "status": 0}])
        self.assertEqual(status, 0)
        self.assertNotIn("slow:", text)

    def test_a_skipped_section_is_passing_but_not_named_clean(self):
        from scripts.review import __main__ as gate

        status, text = _report_with_times(
            gate,
            [
                {"section": "lint", "seconds": 0.3, "status": 0},
                {"section": "private data", "seconds": 0.1, "status": 0},
            ],
            {"lint": "", "private data": "[SKIP] no local overlay on this machine, so nothing was screened\n"},
        )
        self.assertEqual(status, 0)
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

    def test_finding_rows_split_every_located_shape(self):
        from scripts.shared.section_output import _finding_rows

        rows = _finding_rows(
            [
                "scripts/x.py:12:5: bad thing",
                "scripts/x.py:12: bad thing",
                "[FAIL] scripts/x.py:12: bad thing",
                "scripts/x.py: bad thing",
                "bad thing in scripts/x.py:12",
                "family drift: speech is in both",
            ]
        )
        self.assertEqual(rows[0], ["scripts/x.py", "12", ":5: bad thing"])
        self.assertEqual(rows[1], ["scripts/x.py", "12", "bad thing"])
        self.assertEqual(rows[2], ["scripts/x.py", "12", "[FAIL] bad thing"])
        self.assertEqual(rows[3], ["scripts/x.py", "", "bad thing"])
        self.assertEqual(rows[4], ["scripts/x.py", "12", "bad thing in"])
        self.assertEqual(rows[5], ["", "", "family drift: speech is in both"])

    def test_emit_capped_saves_the_full_list_and_names_its_file(self):
        from scripts.shared.section_output import emit_capped

        issues = ["scripts/x.py:1: a", "scripts/x.py:2: b", "scripts/x.py:3: c"]
        with tempfile.TemporaryDirectory() as folder:
            with redirect_stdout(StringIO()) as output:
                emit_capped(issues, 2, Path(folder))
            printed = output.getvalue()
            saved = list(Path(folder).glob("findings-*.txt"))
            content = saved[0].read_text(encoding="utf-8").splitlines() if saved else []
        self.assertIn("and 1 more finding(s) not shown", printed)
        self.assertIn("full list of 3:", printed)
        self.assertEqual(len(saved), 1)
        self.assertEqual(content, issues)

    def test_save_findings_refuses_to_write_an_empty_file(self):
        from scripts.shared.section_output import save_findings

        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                save_findings([], Path(folder))
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_a_verdict_line_falls_back_to_the_last_line_it_has(self):
        from scripts.shared.section_output import verdict_line

        self.assertEqual(verdict_line("noise\n[OK] Layout: 3 files, 0 issues\n"), "Layout: 3 files, 0 issues")
        self.assertEqual(verdict_line("first\nlast line\n"), "last line")
        self.assertEqual(verdict_line(""), "")

    def test_scoped_types_check_only_changed_non_test_modules(self):
        from scripts.review import __main__ as gate

        commands: list[list[str]] = []

        def runner(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            commands.append(command)
            return subprocess.CompletedProcess(args=[], returncode=0)

        seams = gate.TypeSeams(runner=runner)
        paths = [
            "scripts/review/core/reuse.py",
            "scripts/review/checks/spellings.py",
            "scripts/tests/test_a.py",
            "notes/TODO.md",
        ]
        self.assertEqual(gate._scoped_type_check(paths, seams=seams), 0)
        self.assertEqual(commands[0][-1:], ["scripts/review/core/reuse.py"])

    def test_scoped_types_skip_when_only_tests_or_non_python_changed(self):
        from scripts.review import __main__ as gate

        commands: list[list[str]] = []
        seams = gate.TypeSeams(
            runner=lambda command, **_: commands.append(command) or subprocess.CompletedProcess([], 0)
        )
        self.assertEqual(gate._scoped_type_check(["scripts/tests/test_a.py", "notes/TODO.md"], seams=seams), 0)
        self.assertEqual(commands, [])

    def test_a_section_reads_its_arguments_or_the_whole_tree(self):
        from scripts.config import project_config as project_cfg
        from scripts.review.core import sources

        self.assertEqual(
            sources.check_targets([], (".py",), maintained=lambda: [Path("scripts/tests/a.py")]),
            [Path("scripts/tests/a.py")],
        )
        self.assertEqual(sources.check_targets(["notes/TODO.md"], (".py",)), [project_cfg.BASE_DIR / "notes/TODO.md"])

    def test_the_privacy_section_screens_the_whole_tree_when_no_path_arrived(self):
        from scripts.review import __main__ as gate

        calls: list[list[str]] = []
        self.assertEqual(gate._privacy_check([], audit=lambda paths: calls.append(paths) or 0), 0)
        self.assertEqual(calls, [[]])

    def test_the_privacy_section_carries_the_overlay_verdict(self):
        from scripts.review import __main__ as gate

        calls: list[list[str]] = []
        self.assertEqual(gate._privacy_check(["scripts/tests/a.py"], audit=lambda paths: calls.append(paths) or 1), 1)
        self.assertEqual(calls, [["scripts/tests/a.py"]])

    def test_without_an_overlay_the_privacy_section_reports_a_skip(self):
        from scripts.review.audit import private_scan

        calls: list[object] = []

        def runner(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(True)
            return subprocess.CompletedProcess(args=[], returncode=1)

        with redirect_stdout(StringIO()) as output:
            status = private_scan._run_private_audit(
                [], script_provider=lambda: Path("absent") / "audit.py", runner=runner
            )
        self.assertEqual(status, 0)
        self.assertEqual(calls, [])
        self.assertIn("[SKIP]", output.getvalue())

    def test_the_privacy_section_runs_the_overlay_script_in_the_repository(self):
        from scripts.review.audit import private_scan

        calls: list[tuple[list[str], dict[str, object]]] = []

        def runner(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

        self.assertEqual(
            private_scan._run_private_audit(
                ["notes/TODO.md"], script_provider=lambda: Path(private_scan.__file__), runner=runner
            ),
            0,
        )
        command, kwargs = calls[0]
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(command[-1], "notes/TODO.md")
        self.assertEqual(kwargs["cwd"], private_scan.project_cfg.BASE_DIR)
        env = kwargs["env"]
        assert isinstance(env, dict)
        self.assertIn(str(private_scan.project_cfg.BASE_DIR), env["PYTHONPATH"])

    def test_a_prose_only_full_push_runs_the_touched_sections(self):
        from scripts.review import __main__ as gate

        touched_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        full_calls: list[object] = []

        def touched(*args: object, **kwargs: object) -> int:
            touched_calls.append((args, kwargs))
            return 0

        seams = gate.EntrySeams(
            changed=lambda: ["notes/TODO.md"],
            committed=lambda _changed: set(),
            touched=touched,
            full=lambda *_args, **_kwargs: full_calls.append(True) or 0,
        )
        self.assertEqual(gate.main(["--all", "--push"], seams=seams), 0)
        self.assertEqual(touched_calls, [((["--all"], ["notes/TODO.md"]), {"pushing": True, "reuse": set()})])
        self.assertEqual(full_calls, [])

    def test_with_suite_runs_the_suite_only_after_a_green_gate(self):
        from scripts.review import __main__ as gate

        calls: list[str] = []
        seams = gate.EntrySeams(
            hook_due=lambda _label: False, changed=lambda: [], suite=lambda: calls.append("suite") or 0
        )
        self.assertEqual(gate.main(["--push", "--with-suite"], seams=seams), 0)
        self.assertEqual(calls, ["suite"])
        failed = gate.EntrySeams(
            hook_due=lambda _label: False,
            changed=lambda: ["scripts/a.py"],
            committed=lambda _changed: set(),
            touched=lambda *_args, **_kwargs: 1,
            suite=lambda: calls.append("bad") or 0,
        )
        self.assertEqual(gate.main(["--push", "--with-suite"], seams=failed), 1)
        self.assertEqual(calls, ["suite"])
        no_push = gate.EntrySeams(
            hook_due=lambda _label: False, changed=lambda: [], suite=lambda: calls.append("bad") or 0
        )
        self.assertEqual(gate.main(["--with-suite"], seams=no_push), 0)
        self.assertEqual(calls, ["suite"])

    def test_with_suite_propagates_the_suite_status(self):
        from scripts.review import __main__ as gate

        seams = gate.EntrySeams(hook_due=lambda _label: False, changed=lambda: [], suite=lambda: 3)
        self.assertEqual(gate.main(["--push", "--with-suite"], seams=seams), 3)

    def test_a_due_push_runs_the_full_gate(self):
        from scripts.review import __main__ as gate

        changed_calls: list[bool] = []
        reuse_calls, touched_calls, full_calls, full = _entry_recorders()
        seams = gate.EntrySeams(
            hook_due=lambda _label: True,
            last_full_commit=lambda: None,
            changed=lambda: changed_calls.append(True) or [],
            committed=lambda changed: reuse_calls.append(changed) or set(),
            touched=lambda *_args, **_kwargs: touched_calls.append(True) or 0,
            full=full,
        )
        self.assertEqual(gate.main(["--push"], seams=seams), 0)
        self.assertEqual(full_calls, [(([],), {"pushing": True, "changed": None})])
        self.assertEqual(changed_calls, [])
        self.assertEqual(reuse_calls, [])
        self.assertEqual(touched_calls, [])

    def test_a_full_push_keeps_the_composed_reuse_when_explicitly_asked(self):
        from scripts.review import __main__ as gate

        reuse_calls, touched_calls, full_calls, full = _entry_recorders()

        def committed(changed: list[str]) -> set[str]:
            reuse_calls.append(changed)
            return {"spelling", "layout"}

        seams = gate.EntrySeams(
            changed=lambda: ["scripts/shared/consent.py"],
            committed=committed,
            touched=lambda *_args, **_kwargs: touched_calls.append(True) or 0,
            full=full,
        )
        self.assertEqual(gate.main(["--all", "--push"], seams=seams), 0)
        self.assertEqual(reuse_calls, [["scripts/shared/consent.py"]])
        self.assertEqual(
            full_calls,
            [
                (
                    (["--all"],),
                    {"reuse": {"spelling", "layout"}, "pushing": True, "changed": ["scripts/shared/consent.py"]},
                )
            ],
        )
        self.assertEqual(touched_calls, [])

    def test_a_push_with_a_change_set_scopes_types_dead_code_inventory_and_privacy_to_the_range(self):
        from scripts.review import __main__ as gate

        captured: dict[str, list[gate.Section]] = {}
        scoped_types_calls: list[list[str]] = []
        full_types_calls: list[bool] = []
        scoped_dead_calls: list[tuple[list[str], bool]] = []
        full_dead_calls: list[bool] = []
        inventory_calls: list[tuple[object, list[str] | None]] = []
        privacy_calls: list[list[str]] = []

        def run_and_report(sections, _summary, _verbose):
            captured["sections"] = sections
            return {}

        def scoped_dead(paths: list[str], *, data_changed: bool = False) -> int:
            scoped_dead_calls.append((paths, data_changed))
            return 0

        seams = gate.GateSeams(
            package_summary=lambda: {},
            prune=lambda: None,
            write_timings=lambda: Path("timings.json"),
            scoped_type_check=lambda paths: scoped_types_calls.append(paths) or 0,
            type_check=lambda: full_types_calls.append(True) or 0,
            dead_code_scoped=scoped_dead,
            dead_code_main=lambda *_args: full_dead_calls.append(True) or 0,
            inventory_check=lambda counts, paths=None: inventory_calls.append((counts, paths)) or 0,
            privacy_check=lambda paths: privacy_calls.append(paths) or 0,
            report_sections=lambda _printed: 0,
        )
        gate._full_gate(
            ["--summary"],
            pushing=True,
            changed=["scripts/review/core/reuse.py", "notes/TODO.md"],
            report=run_and_report,
            seams=seams,
        )
        by_name = {section.name: section for section in captured["sections"]}
        by_name["types"].run()
        self.assertEqual(scoped_types_calls, [["scripts/review/core/reuse.py"]])
        self.assertEqual(full_types_calls, [])
        by_name["dead code"].run()
        self.assertEqual(scoped_dead_calls, [(["scripts/review/core/reuse.py"], False)])
        self.assertEqual(full_dead_calls, [])
        by_name["inventory"].run()
        self.assertEqual(inventory_calls, [({}, ["scripts/review/core/reuse.py"])])
        by_name["private data"].run()
        self.assertEqual(privacy_calls, [["scripts/review/core/reuse.py", "notes/TODO.md"]])

    def test_formatting_targets_the_change_and_drops_a_deleted_file(self):
        from scripts.review.tools import format_py

        live = "scripts/review/tools/format_py.py"
        self.assertEqual(format_py._python_targets(False, changed=lambda: ["notes/TODO.md", live]), [live])
        self.assertEqual(format_py._python_targets(False, changed=lambda: ["scripts/gone.py"]), ["."])
        self.assertEqual(format_py._python_targets(False, changed=lambda: ["notes/TODO.md"]), ["."])
        self.assertEqual(format_py._python_targets(True), ["."])

    def test_staged_formatter_fixes_restages_and_regenerates_pages(self):
        from scripts.review.tools import format_staged

        commands: list[list[str]] = []
        writes: list[bool] = []

        def runner(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            commands.append(command)
            return subprocess.CompletedProcess(args=[], returncode=0)

        def staged(suffixes: tuple[str, ...]) -> list[str]:
            if ".js" in suffixes:
                return ["app.js"]
            if ".md" in suffixes:
                return ["a.py", "notes.md"]
            return ["a.py"]

        seams = format_staged.FormatStagedSeams(
            staged=staged,
            codespell=lambda: "codespell",
            bun=lambda: "bun",
            runner=runner,
            writer=lambda: writes.append(True),
        )
        self.assertEqual(format_staged.main(seams=seams), 0)
        self.assertEqual(writes, [True])
        self.assertTrue(any("ruff" in command for command in commands))
        self.assertTrue(any(command[:2] == ["bun", "fmt"] for command in commands))
        restage = commands[-1]
        self.assertEqual(restage[:3], ["git", "add", "--"])
        self.assertIn("a.py", restage)
        self.assertIn("notes.md", restage)
        self.assertIn("app.js", restage)


if __name__ == "__main__":
    unittest.main()
