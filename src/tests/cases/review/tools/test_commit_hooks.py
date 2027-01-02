"""Grouped commit hook checks stay quiet on success and show individual detail only on failure."""

import contextlib
import io
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.config import project_config as project_cfg
from src.review.audit import inventory_code
from src.review.tools import commit_hooks


class CommitHookGroupTests(unittest.TestCase):
    def test_success_prints_one_line_and_hides_check_output(self):
        def noisy():
            print("[DETAIL] individual detail")
            return 0

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            status = commit_hooks._run_group(
                "fast commit checks", [commit_hooks.Check("first", noisy), commit_hooks.Check("second", lambda: 0)]
            )
        self.assertEqual(status, 0)
        self.assertEqual(buffer.getvalue().splitlines(), ["[OK] fast commit checks: first, second"])

    def test_failure_shows_only_the_failed_check_and_stops(self):
        calls: list[str] = []

        def failing():
            calls.append("failing")
            print("[DETAIL] specific failure detail")
            return 2

        def later():
            calls.append("later")
            return 0

        buffer = io.StringIO()
        checks = [
            commit_hooks.Check("first", lambda: 0),
            commit_hooks.Check("failing", failing),
            commit_hooks.Check("later", later),
        ]
        with contextlib.redirect_stdout(buffer):
            status = commit_hooks._run_group("fast commit checks", checks)
        self.assertEqual(status, 2)
        self.assertEqual(calls, ["failing"])
        self.assertEqual(
            buffer.getvalue().splitlines(), ["[FAIL] fast commit checks: failing", "[DETAIL] specific failure detail"]
        )

    def test_fast_checks_run_line_limits_and_line_length_before_policy(self):
        names = [check.name for check in commit_hooks._fast_checks()]
        self.assertLess(names.index("line limits"), names.index("ASCII punctuation"))
        self.assertLess(names.index("line length"), names.index("ASCII punctuation"))
        with TemporaryDirectory() as folder:
            root = Path(folder)
            over = root / "over.py"
            over.write_text("\n".join(["x = 1"] * 801), encoding="utf-8")
            ok = root / "ok.py"
            ok.write_text("\n".join(["x = 1"] * 800), encoding="utf-8")
            issues = inventory_code.line_limit_issues([over, ok])
        self.assertEqual(len(issues), 1)
        self.assertIn("801 lines", issues[0])

    def test_staged_text_files_skip_excluded_and_missing_paths(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "note.md").write_text("text", encoding="utf-8")
            data_dir = project_cfg.DATA_DIR.name
            (root / data_dir).mkdir()
            (root / data_dir / "note.md").write_text("text", encoding="utf-8")
            with contextlib.chdir(root):
                selected = commit_hooks._selected_text_files(["note.md", f"{data_dir}/note.md", "missing.md"])
            self.assertEqual(selected, ["note.md"])

    def test_report_failure_hides_success_and_prints_failure_output(self):
        successful = subprocess.CompletedProcess([], 0, stdout="hidden\n", stderr="")
        quiet = io.StringIO()
        with contextlib.redirect_stdout(quiet):
            commit_hooks._report_failure(successful)
        self.assertEqual(quiet.getvalue(), "")

        failing = subprocess.CompletedProcess([], 3, stdout="detail\n", stderr="")
        noisy = io.StringIO()
        with contextlib.redirect_stdout(noisy):
            commit_hooks._report_failure(failing)
        self.assertEqual(noisy.getvalue(), "detail\n")

    def test_pre_push_checks_run_upstream_then_harness_then_review(self):
        names = [check.name for check in commit_hooks._pre_push_checks()]
        self.assertEqual(names, ["upstream sync", "harness policy tests", "review gate and suite"])

    def test_staged_yaml_refreshes_its_generated_page_and_restages_it(self):
        from src.review.tools import format_staged

        commands: list[list[str]] = []
        source = project_cfg.repo_relative(project_cfg.FUTURE_MODELS_PATH)

        def staged(suffixes: tuple[str, ...]) -> list[str]:
            return [source] if suffixes == (".yaml", ".yml", ".json") else []

        def runner(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            commands.append(command)
            return subprocess.CompletedProcess(args=[], returncode=0)

        seams = format_staged.FormatStagedSeams(staged=staged, runner=runner, codespell=lambda: "", bun=lambda: "")
        self.assertEqual(format_staged.main(seams=seams), 0)
        self.assertIn([sys.executable, "-m", "src.tools.reporting.model_memory", "--write-future-page"], commands)
        restage = commands[-1]
        self.assertEqual(restage[:3], ["git", "add", "--"])
        self.assertIn(str(project_cfg.GENERATED_FUTURE_MODELS_PAGE), restage)


if __name__ == "__main__":
    unittest.main()
