"""Feature removal applies in both modes, and grading counts tests from the junit report."""

import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.benchmarks.exercise.runner import _parse_junit
from scripts.benchmarks.feature_impl.cases import CASES
from scripts.benchmarks.feature_impl.sandbox import _apply_removal
from scripts.config import project_config as project_cfg


class FeatureRemovalTests(unittest.TestCase):
    def _root_with_case_files(self, folder: Path):
        case = CASES["speech-rate"]
        for relative in (case.code_path, case.test_path):
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(project_cfg.BASE_DIR / relative, target)
        return case

    def test_code_only_removes_the_implementation_and_keeps_the_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            case = self._root_with_case_files(root)
            _apply_removal(root, case, "code-only")
            code = (root / case.code_path).read_text(encoding="utf-8")
            tests = (root / case.test_path).read_text(encoding="utf-8")
            self.assertNotIn("def speech_rate", code)
            self.assertNotIn("DEFAULT_SPEECH_RATE", code)
            self.assertIn(case.test_old, tests)

    def test_tests_removed_mode_removes_both_blocks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            case = self._root_with_case_files(root)
            _apply_removal(root, case, "tests-removed")
            self.assertNotIn("def speech_rate", (root / case.code_path).read_text(encoding="utf-8"))
            self.assertNotIn(case.test_old, (root / case.test_path).read_text(encoding="utf-8"))

    def test_an_unknown_mode_is_refused_before_any_edit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            case = self._root_with_case_files(root)
            with self.assertRaises(ValueError):
                _apply_removal(root, case, "everything")
            self.assertIn("def speech_rate", (root / case.code_path).read_text(encoding="utf-8"))

    def test_the_case_blocks_occur_once_in_the_real_files(self):
        case = CASES["speech-rate"]
        code = (project_cfg.BASE_DIR / case.code_path).read_text(encoding="utf-8")
        tests = (project_cfg.BASE_DIR / case.test_path).read_text(encoding="utf-8")
        self.assertEqual(code.count(case.code_old), 1)
        self.assertEqual(tests.count(case.test_old), 1)

    def test_junit_counts_separate_passed_failed_errors_and_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tests.xml"
            path.write_text(
                '<testsuites><testsuite tests="5" failures="1" errors="1" skipped="1">'
                "<testcase /><testcase /><testcase /><testcase /><testcase /></testsuite></testsuites>",
                encoding="utf-8",
            )
            self.assertEqual(_parse_junit(path), {"run": 5, "passed": 2, "failed": 1, "errors": 1, "skipped": 1})


if __name__ == "__main__":
    unittest.main()
