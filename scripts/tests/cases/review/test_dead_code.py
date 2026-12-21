"""The dead-code section: which vulture lines count, and when a change can move its verdict."""

import ast
import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.review.checks import dead_code

SOURCE = """\
def helper() -> int:
    return 1
"""


def _run_main(paths: list[str]) -> tuple[int, list[list[str]]]:
    done = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    commands: list[list[str]] = []

    def executor(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return done

    with contextlib.redirect_stdout(io.StringIO()):
        status = dead_code.main(paths, executor=executor)
    return status, commands


class FindingTests(unittest.TestCase):
    def test_an_unused_function_is_a_finding(self):
        line = "scripts/tools/cleanup.py:249: unused function '_report' (60% confidence)"
        self.assertEqual(dead_code._findings(line), [line])

    def test_an_unreachable_block_is_a_finding(self):
        line = "scripts/tools/y.py:9: unreachable code after 'return' (100% confidence)"
        self.assertEqual(dead_code._findings(line), [line])

    def test_a_method_or_attribute_a_framework_reads_outside_the_scan_is_not_a_finding(self):
        output = "\n".join(
            [
                "scripts/launchers/x.py:1: unused method 'close_connection' (60% confidence)",
                "scripts/launchers/x.py:2: unused attribute 'daemon_threads' (60% confidence)",
                "scripts/config/models/ids.py:3: unused variable 'QWEN' (60% confidence)",
            ]
        )
        self.assertEqual(dead_code._findings(output), [])

    def test_a_class_in_a_discovered_test_file_is_read_by_the_suite_and_dropped(self):
        line = "scripts/tests/cases/review/test_dead_code.py:4: unused class 'Cases' (60% confidence)"
        self.assertEqual(dead_code._findings(line), [])

    def test_a_class_in_a_suite_listed_module_is_read_by_the_registry_and_dropped(self):
        line = "scripts/tests/cases/suites/framework_builds.py:19: unused class 'FrameworkBuilds' (60% confidence)"
        self.assertEqual(dead_code._findings(line), [])

    def test_a_class_the_suite_imports_is_still_a_finding(self):
        line = "scripts/tests/shared/helper.py:4: unused class 'Helper' (60% confidence)"
        self.assertEqual(dead_code._findings(line), [line])


class IdentifierTests(unittest.TestCase):
    def test_every_name_a_file_defines_imports_or_spells_is_counted(self):
        tree = ast.parse("import os\nfrom a import b as c\n\n\ndef f(x):\n    return os.path, c(x)\n")
        self.assertEqual(dead_code._identifiers(tree)["os"], 2)
        self.assertEqual(dead_code._identifiers(tree)["c"], 2)
        self.assertEqual(dead_code._identifiers(tree)["f"], 1)
        self.assertEqual(dead_code._identifiers(tree)["x"], 2)

    def test_a_second_spelling_of_the_same_name_still_changes_the_multiset(self):
        before = dead_code._identifiers(ast.parse("f()\nf()\n"))
        after = dead_code._identifiers(ast.parse("f()\n"))
        self.assertNotEqual(before, after)


class VerdictTests(unittest.TestCase):
    def test_an_empty_change_set_never_skips_the_scan(self):
        self.assertFalse(dead_code._verdict_cannot_change([]))

    def _source_root(self, folder: str) -> Path:
        root = Path(folder)
        (root / "scripts").mkdir()
        (root / "scripts" / "a.py").write_text(SOURCE, encoding="utf-8")
        return root

    def test_a_deleted_module_never_skips_the_scan(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(dead_code._verdict_cannot_change(["scripts/gone.py"], Path(folder)))

    def test_the_same_names_as_upstream_skip_the_scan(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self._source_root(folder)
            self.assertTrue(
                dead_code._verdict_cannot_change(["scripts/a.py"], root, git_text=lambda *_args, **_kwargs: SOURCE)
            )

    def test_a_name_that_disappeared_runs_the_scan(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self._source_root(folder)
            self.assertFalse(
                dead_code._verdict_cannot_change(["scripts/a.py"], root, git_text=lambda *_args, **_kwargs: "")
            )

    def test_a_new_file_runs_the_scan_because_upstream_has_no_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self._source_root(folder)
            self.assertFalse(
                dead_code._verdict_cannot_change(["scripts/a.py"], root, git_text=lambda *_args, **_kwargs: None)
            )


class ChunkTests(unittest.TestCase):
    def test_the_scan_chunks_below_the_windows_command_line_limit(self):
        paths = [f"scripts/chunked/module{index}.py" for index in range(201)]
        status, commands = _run_main(paths)
        self.assertEqual(status, 0)
        self.assertEqual(len(commands), 2)
        self.assertEqual(len(commands[0]), 205)


class DefaultScanTests(unittest.TestCase):
    def test_the_whole_tree_scan_is_one_directory_argument(self):
        status, commands = _run_main([])
        self.assertEqual(status, 0)
        self.assertEqual(len(commands), 1)
        self.assertEqual(commands[0][3], str(dead_code.project_cfg.SCRIPTS_DIR))


class ScopedTests(unittest.TestCase):
    def test_an_unchanging_change_reports_the_skip_instead_of_scanning(self):
        scans: list[list[str]] = []

        def scan(argv: list[str]) -> int:
            scans.append(argv)
            return 0

        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(dead_code.scoped(["scripts/a.py"], verdict=lambda *_args: True, scan=scan), 0)
        self.assertEqual(scans, [])
        self.assertIn("verdict stands", output.getvalue())

    def test_a_moving_verdict_scans_the_whole_tree(self):
        scans: list[list[str]] = []

        def scan(argv: list[str]) -> int:
            scans.append(argv)
            return 1

        self.assertEqual(dead_code.scoped(["scripts/a.py"], verdict=lambda *_args: False, scan=scan), 1)
        self.assertEqual(scans, [[]])


if __name__ == "__main__":
    unittest.main()
