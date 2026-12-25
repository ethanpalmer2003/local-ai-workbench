"""Grouped commit hook checks stay quiet on success and show individual detail only on failure."""

import contextlib
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.review.tools import commit_hooks


class CommitHookGroupTests(unittest.TestCase):
    def test_success_prints_one_line_and_hides_check_output(self):
        def noisy():
            print("individual detail")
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
            print("specific failure detail")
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
            buffer.getvalue().splitlines(), ["[FAIL] fast commit checks: failing", "specific failure detail"]
        )

    def test_staged_text_files_skip_excluded_and_missing_paths(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "note.md").write_text("text", encoding="utf-8")
            (root / "data").mkdir()
            (root / "data" / "note.md").write_text("text", encoding="utf-8")
            with contextlib.chdir(root):
                selected = commit_hooks._selected_text_files(["note.md", "data/note.md", "missing.md"])
            self.assertEqual(selected, ["note.md"])


if __name__ == "__main__":
    unittest.main()
