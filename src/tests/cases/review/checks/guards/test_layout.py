"""Layout rules: component ownership, folder naming, limits and file placement."""

import tempfile
import unittest
from pathlib import Path

from src.config import project_config as project_cfg
from src.review.checks import layout, layout_batch_rules
from src.tools.maintenance import local_state


class PolicyTests(unittest.TestCase):
    def test_documented_complexity_limit_matches_config(self):
        self.assertEqual(layout._policy_limit_issues(), [])

    def test_an_unowned_model_folder_warns_instead_of_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "staging").mkdir()
            self.assertEqual(
                local_state._model_root_warnings(root, components={}), [f"Unregistered model root: {root / 'staging'}"]
            )

    def test_a_file_without_a_role_in_a_high_level_folder_is_rejected(self):
        self.assertEqual(
            layout._placement_issues(project_cfg.BASE_DIR / "stray.txt"),
            ["File has no place in the workspace root: stray.txt"],
        )
        self.assertEqual(
            layout._placement_issues(project_cfg.BASE_DIR / "docs" / "stray.py"),
            ["File has no place in docs: stray.py"],
        )

    def test_a_role_tree_rejects_an_unexpected_type_at_depth(self):
        self.assertEqual(
            layout._placement_issues(project_cfg.BASE_DIR / "src/config/models/stray.exe"),
            ["File has no place in src/config/models: stray.exe"],
        )
        self.assertEqual(
            layout._placement_issues(project_cfg.BASE_DIR / "scripts/windows/checks/stray.json"),
            ["File has no place in scripts/windows/checks: stray.json"],
        )

    def test_known_root_files_and_role_types_pass(self):
        self.assertIsNone(layout._placement_issues(project_cfg.BASE_DIR / "README.md"))
        self.assertIsNone(layout._placement_issues(project_cfg.BASE_DIR / "docs" / "TODO.md"))
        self.assertIsNone(layout._placement_issues(project_cfg.BASE_DIR / "src/config/models/catalog.json"))
        self.assertIsNone(
            layout._placement_issues(project_cfg.BASE_DIR / "bin/windows/browser/comfyui/launch_comfyui.bat")
        )

    def test_placement_reads_tracked_files_only(self):
        stray = project_cfg.BASE_DIR / "stray.txt"
        self.assertEqual(
            layout._tracked_placement_issues([stray]), ["File has no place in the workspace root: stray.txt"]
        )
        self.assertEqual(layout._tracked_placement_issues([]), [])

    def test_a_package_holding_only_an_empty_init_is_a_placeholder(self):
        from src.tests.shared.paths import CasePaths

        with CasePaths(__file__).temporary_directory() as folder:
            package = Path(folder) / "package"
            package.mkdir()
            init = package / "__init__.py"
            init.touch()
            self.assertEqual(
                layout._empty_shell_issues([init]),
                [f"Empty package shell: {package.relative_to(project_cfg.BASE_DIR).as_posix()}"],
            )

    def test_an_empty_folder_in_the_tests_tree_is_reported(self):
        from src.tests.shared.paths import CasePaths

        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "tests" / "notes" / "empty").mkdir(parents=True)
            (root / "tests" / "notes" / "full").mkdir(parents=True)
            (root / "tests" / "notes" / "full" / "page.md").write_text("x", encoding="utf-8")
            (root / "docs").mkdir()
            self.assertEqual(
                layout._empty_folder_issues(base=root, tests_dir=root / "tests"), ["Empty folder: tests/notes/empty"]
            )

    def test_a_tools_purpose_folder_is_not_a_component(self):
        self.assertEqual(layout._owner_issue(project_cfg.SRC_DIR / "tools" / "maintenance" / "cleanup.py"), [])

    def test_a_batch_outside_the_entry_point_tree_is_reported(self):
        stray = project_cfg.SRC_DIR / "tools" / "run_thing.bat"
        wrapper = project_cfg.SCRIPTS_DIR / "windows" / "checks" / "check_repo.bat"
        self.assertEqual(
            layout._batch_placement_issues([stray, wrapper]),
            ["Batch outside the entry-point trees: src/tools/run_thing.bat"],
        )

    def test_a_batch_hands_its_run_to_the_shared_runner(self):
        self.assertEqual(
            layout_batch_rules._batch_runner_issue(
                "scripts/windows/checks/test_full.bat",
                'set "RUN_MODULE=src.tests.validate"\ncall "%~dp0../_run.bat" %*\n',
            ),
            [],
        )
        self.assertEqual(
            layout_batch_rules._batch_runner_issue(
                "scripts/windows/checks/test_full.bat", 'set "RUN_MODULE=src.tests.validate"\n'
            ),
            ["Batch hands no run to _run.bat: scripts/windows/checks/test_full.bat"],
        )
        self.assertEqual(
            layout_batch_rules._batch_runner_issue(
                "scripts/windows/checks/test_full.bat",
                'call "%~dp0../_run.bat" %*\n".venv/Scripts/python.exe" -m src.tests.validate\n',
            ),
            ["Batch runs the venv python itself instead of only _run.bat: scripts/windows/checks/test_full.bat"],
        )

    def test_a_batch_shell_mirror_must_exist_and_name_the_same_module(self):
        """A routine batch needs a mirror. a Windows-only batch has none."""
        relative = "scripts/windows/checks/test_full.bat"
        text = 'set "RUN_MODULE=src.tests.validate"\n'
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bat = root / "scripts" / "windows" / "checks" / "test_full.bat"
            bat.parent.mkdir(parents=True)
            bat.write_text(text, encoding="utf-8")
            self.assertEqual(
                layout_batch_rules._shell_mirror_issue(bat, relative, text), [f"Batch has no shell mirror: {relative}"]
            )
            mirror = root / "scripts" / "linux" / "checks" / "test_full.sh"
            mirror.parent.mkdir(parents=True)
            mirror.write_text('RUN_MODULE="src.tests.validate"\n', encoding="utf-8")
            self.assertEqual(layout_batch_rules._shell_mirror_issue(bat, relative, text), [])
            mirror.write_text('RUN_MODULE="src.other"\n', encoding="utf-8")
            self.assertEqual(
                layout_batch_rules._shell_mirror_issue(bat, relative, text),
                [f"Shell mirror RUN_MODULE differs from its batch: {relative}"],
            )
            mirror.unlink()
            self.assertEqual(
                layout_batch_rules._shell_mirror_issue(bat, relative, text), [f"Batch has no shell mirror: {relative}"]
            )
            windows_only = "bin/windows/browser/comfyui/launch_comfyui.bat"
            self.assertEqual(layout_batch_rules._shell_mirror_issue(bat, windows_only, text), [])

    def test_a_comment_mentioning_the_venv_is_not_an_invocation(self):
        self.assertEqual(
            layout_batch_rules._batch_runner_issue(
                "scripts/windows/checks/test_full.bat",
                'rem calls .venv/Scripts/python.exe -m src.tests.validate\ncall "%~dp0../_run.bat" %*\n',
            ),
            [],
        )

    def test_a_batch_waits_for_enter_only_through_the_shared_pause_settings(self):
        self.assertEqual(
            layout_batch_rules._batch_pause_issue("scripts/windows/checks/x.bat", "echo done\npause\n"),
            ["Batch pauses without the shared pause settings: scripts/windows/checks/x.bat"],
        )
        helper = "call :pause_wanted %RUN_EXIT%\nif not errorlevel 1 pause\n"
        self.assertEqual(layout_batch_rules._batch_pause_issue("scripts/windows/checks/x.bat", helper), [])
        self.assertEqual(
            layout_batch_rules._batch_pause_issue("scripts/windows/_run.bat", "echo done\nexit /b 0\n"),
            ["Batch runner must use src.shared.batch_pause: scripts/windows/_run.bat"],
        )
        self.assertEqual(
            layout_batch_rules._batch_pause_issue(
                "scripts/windows/_run.bat", "python -m src.shared.batch_pause --exit 0\n"
            ),
            [],
        )

    def test_a_shell_wrapper_waits_for_enter_only_through_the_shared_pause_settings(self):
        relative = "scripts/linux/checks/x.sh"
        self.assertEqual(
            layout_batch_rules._shell_wait_issue(relative, "echo done\nexit 0\n"),
            ["Shell wrapper must use src.shared.batch_pause: scripts/linux/checks/x.sh"],
        )
        self.assertEqual(layout_batch_rules._shell_wait_issue(relative, 'exec "$(dirname "$0")/../_run.sh" "$@"\n'), [])
        self.assertEqual(
            layout_batch_rules._shell_wait_issue(
                relative, "trap close_on_error EXIT\npython -m src.shared.batch_pause --exit $?\n"
            ),
            [],
        )

    def test_the_windows_only_comfyui_pair_stays_out_of_the_pause_audit(self):
        batch = "scripts/windows/browser/comfyui/comfyui_bootstrap.bat"
        self.assertEqual(layout_batch_rules._batch_pause_issue(batch, "echo done\npause\n"), [])

    def test_the_runner_and_the_batches_that_cannot_delegate_run_alone(self):
        for relative in sorted(layout_batch_rules.BATCH_RUNS_ALONE):
            self.assertEqual(layout_batch_rules._batch_runner_issue(relative, '".venv/Scripts/python.exe" -m x\n'), [])
        self.assertIn("scripts/windows/_run.bat", layout_batch_rules.BATCH_RUNS_ALONE)
        self.assertNotIn("bin/windows/browser/launch_workbench.bat", layout_batch_rules.BATCH_RUNS_ALONE)

    def test_a_batch_that_skips_the_runner_must_call_the_root_check(self):
        self.assertEqual(
            layout_batch_rules._root_check_issue(
                "scripts/windows/models/x.bat", 'call "%~dp0../_root.bat" "%~dp0../../.." %~nx0\n'
            ),
            [],
        )
        self.assertEqual(
            layout_batch_rules._root_check_issue("scripts/windows/models/x.bat", 'call "%~dp0../_run.bat" %*\n'), []
        )
        self.assertEqual(layout_batch_rules._root_check_issue("scripts/windows/_root.bat", ""), [])
        self.assertEqual(
            layout_batch_rules._root_check_issue("scripts/windows/models/x.bat", '".venv/Scripts/python.exe" -m x\n'),
            [
                "Batch neither calls _run.bat nor scripts/windows/_root.bat, so it never checks its root: "
                "scripts/windows/models/x.bat"
            ],
        )

    def test_a_root_folder_holding_no_tracked_file_is_a_leftover(self):
        from src.tests.shared.paths import CasePaths

        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "workspace"
            (root / "bin").mkdir(parents=True)
            (root / "data").mkdir()
            (root / "docs").mkdir()
            tracked = root / "docs" / "TODO.md"
            tracked.touch()
            self.assertEqual(
                local_state._root_folder_issues(root, tracked=[tracked]),
                ["Unexpected root folder: bin (no tracked file, not a runtime root)"],
            )


class TrashPathTests(unittest.TestCase):
    def _issues(self, source: str) -> list[str]:
        """a fixture under runs/temp/scratch, because the rule excuses the tests tree's own trash folders."""
        folder = project_cfg.TEMP_ROOT / "scratch" / "trash-path-fixture"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "MODULE.py"
        path.write_text(source, encoding="utf-8")
        try:
            return layout._trash_path_issues([path])
        finally:
            path.unlink()
            folder.rmdir()

    def test_a_second_module_building_the_trash_path_is_reported(self):
        issues = self._issues("from pathlib import Path\nTRASH = Path('D:/work/repo') / 'trash'\n")
        self.assertEqual(len(issues), 1)
        self.assertIn("joins a 'trash' path", issues[0])

    def test_a_path_that_only_reads_a_file_under_trash_is_left_alone(self):
        self.assertEqual(self._issues("from pathlib import Path\nNAME = 'trash/2020-01-01'\n"), [])

    def test_the_committed_tree_builds_the_trash_path_once(self):
        self.assertEqual(layout._trash_path_issues(), [])


class ScopedLayoutTests(unittest.TestCase):
    def test_structural_changes_take_the_full_audit(self):
        calls: list[str] = []
        seams = layout.ScopedSeams(
            main=lambda: calls.append("main") or 7,
            owner=lambda _path: calls.append("owner") or [],
            index=lambda **_kwargs: calls.append("index") or [],
        )
        for paths in ([], ["src/config/models/catalog.json"], ["docs/deleted.md"], ["README.md"]):
            calls.clear()
            self.assertEqual(layout.scoped(paths, seams=seams), 7)
            self.assertEqual(calls, ["main"])

    def test_a_content_edit_checks_only_its_own_file(self):
        calls: list[tuple[object, ...]] = []

        def main() -> int:
            calls.append(("main",))
            return 1

        def owner(path: Path) -> list[str]:
            calls.append(("owner", path))
            return []

        def index(*, paths: list[str]) -> list[str]:
            calls.append(("index", paths))
            return []

        seams = layout.ScopedSeams(main=main, owner=owner, index=index)
        self.assertEqual(layout.scoped(["docs/TODO.md"], seams=seams), 0)
        self.assertEqual(calls, [("owner", project_cfg.BASE_DIR / "docs/TODO.md"), ("index", [])])
