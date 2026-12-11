"""The dead-code section: which vulture lines count, and when a change can move its verdict."""

import ast
import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.review.checks import dead_code

SOURCE = """\
def helper() -> int:
    return 1
"""


class FindingTests(unittest.TestCase):
    def test_an_unused_function_is_a_finding(self):
        line = "scripts/tools/cleanup.py:249: unused function '_report' (60% confidence)"
        self.assertEqual(dead_code.findings(line), [line])

    def test_an_unreachable_block_is_a_finding(self):
        line = "scripts/tools/y.py:9: unreachable code after 'return' (100% confidence)"
        self.assertEqual(dead_code.findings(line), [line])

    def test_a_method_or_attribute_a_framework_reads_outside_the_scan_is_not_a_finding(self):
        output = "\n".join(
            [
                "scripts/launchers/x.py:1: unused method 'close_connection' (60% confidence)",
                "scripts/launchers/x.py:2: unused attribute 'daemon_threads' (60% confidence)",
                "scripts/config/models/ids.py:3: unused variable 'QWEN' (60% confidence)",
            ]
        )
        self.assertEqual(dead_code.findings(output), [])

    def test_a_class_in_a_discovered_test_file_is_read_by_the_suite_and_dropped(self):
        line = "scripts/tests/cases/review/test_dead_code.py:4: unused class 'Cases' (60% confidence)"
        self.assertEqual(dead_code.findings(line), [])

    def test_a_class_the_suite_imports_is_still_a_finding(self):
        line = "scripts/tests/shared/helper.py:4: unused class 'Helper' (60% confidence)"
        self.assertEqual(dead_code.findings(line), [line])


class IdentifierTests(unittest.TestCase):
    def test_every_name_a_file_defines_imports_or_spells_is_counted(self):
        tree = ast.parse("import os\nfrom a import b as c\n\n\ndef f(x):\n    return os.path, c(x)\n")
        self.assertEqual(dead_code.identifiers(tree)["os"], 2)
        self.assertEqual(dead_code.identifiers(tree)["c"], 2)
        self.assertEqual(dead_code.identifiers(tree)["f"], 1)
        self.assertEqual(dead_code.identifiers(tree)["x"], 2)

    def test_a_second_spelling_of_the_same_name_still_changes_the_multiset(self):
        before = dead_code.identifiers(ast.parse("f()\nf()\n"))
        after = dead_code.identifiers(ast.parse("f()\n"))
        self.assertNotEqual(before, after)


class VerdictTests(unittest.TestCase):
    def test_an_empty_change_set_never_skips_the_scan(self):
        self.assertFalse(dead_code.verdict_cannot_change([]))

    def test_a_deleted_module_never_skips_the_scan(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(dead_code.verdict_cannot_change(["scripts/gone.py"], Path(folder)))

    def test_the_same_names_as_upstream_skip_the_scan(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "scripts").mkdir()
            (root / "scripts" / "a.py").write_text(SOURCE, encoding="utf-8")
            with patch.object(dead_code, "git_text_or_none", return_value=SOURCE):
                self.assertTrue(dead_code.verdict_cannot_change(["scripts/a.py"], root))

    def test_a_name_that_disappeared_runs_the_scan(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "scripts").mkdir()
            (root / "scripts" / "a.py").write_text(SOURCE, encoding="utf-8")
            with patch.object(dead_code, "git_text_or_none", return_value=""):
                self.assertFalse(dead_code.verdict_cannot_change(["scripts/a.py"], root))

    def test_a_new_file_runs_the_scan_because_upstream_has_no_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "scripts").mkdir()
            (root / "scripts" / "a.py").write_text(SOURCE, encoding="utf-8")
            with patch.object(dead_code, "git_text_or_none", return_value=None):
                self.assertFalse(dead_code.verdict_cannot_change(["scripts/a.py"], root))


class ChunkTests(unittest.TestCase):
    def test_the_scan_chunks_below_the_windows_command_line_limit(self):
        paths = [f"scripts/chunked/module{index}.py" for index in range(201)]
        done = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with (
            patch.object(dead_code.subprocess, "run", return_value=done) as run,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(dead_code.main(paths), 0)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(len(run.call_args_list[0].args[0]), 205)


class DefaultScanTests(unittest.TestCase):
    def test_the_whole_tree_scan_is_one_directory_argument(self):
        done = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with (
            patch.object(dead_code.subprocess, "run", return_value=done) as run,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(dead_code.main([]), 0)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args_list[0].args[0][3], str(dead_code.project_cfg.SCRIPTS_DIR))


class ScopedTests(unittest.TestCase):
    def test_an_unchanging_change_reports_the_skip_instead_of_scanning(self):
        with (
            patch.object(dead_code, "verdict_cannot_change", return_value=True),
            patch.object(dead_code, "main") as scan,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(dead_code.scoped(["scripts/a.py"]), 0)
        scan.assert_not_called()
        self.assertIn("the verdict cannot move", output.getvalue())

    def test_a_moving_verdict_scans_the_whole_tree(self):
        with (
            patch.object(dead_code, "verdict_cannot_change", return_value=False),
            patch.object(dead_code, "main", return_value=1) as scan,
        ):
            self.assertEqual(dead_code.scoped(["scripts/a.py"]), 1)
        scan.assert_called_once_with([])


if __name__ == "__main__":
    unittest.main()
