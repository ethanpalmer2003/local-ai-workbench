"""The bounded locator stops at its depth or fails above its file budget, skips hidden folders and names a miss."""

import contextlib
import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scripts.review.audit import locate_files
from scripts.tests.shared.paths import CasePaths


class LocateTests(unittest.TestCase):
    def _tree(self, root: Path) -> None:
        (root / "a/b").mkdir(parents=True)
        (root / "top.gguf").write_bytes(b"x")
        (root / "a/mid.GGUF").write_bytes(b"x")
        (root / "a/b/deep.gguf").write_bytes(b"x")
        (root / ".hidden").mkdir()
        (root / ".hidden/skip.gguf").write_bytes(b"x")

    def test_matches_are_found_to_the_configured_depth_only(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            self._tree(root)
            names = sorted(path.name for path in locate_files._locate([".gguf"], [root], depth=2))
        self.assertEqual(names, ["mid.GGUF", "top.gguf"])

    def test_a_missing_root_is_ignored(self):
        with CasePaths(__file__).temporary_directory() as folder:
            found = locate_files._locate([".gguf"], [Path(folder) / "absent"], depth=4)
        self.assertEqual(found, [])

    def test_file_budget_reaches_a_deep_tree_without_a_depth_limit(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            deep = root / "a/b/c/d/e/f/deep.gguf"
            deep.parent.mkdir(parents=True)
            deep.write_bytes(b"x")
            self.assertEqual(locate_files._locate([".gguf"], [root]), [])
            self.assertEqual(locate_files._locate([".gguf"], [root], max_files=10), [deep])

    def test_file_budget_fails_above_the_target_file_count(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            for name in ("one.gguf", "two.gguf", "three.txt"):
                (root / name).write_bytes(b"x")
            with self.assertRaises(locate_files.FileLimitError) as caught:
                locate_files._search([".gguf"], [root], max_files=2)
            self.assertEqual((caught.exception.limit, caught.exception.count), (2, 3))
            self.assertEqual(
                sorted(path.name for path in locate_files._search([".gguf"], [root], max_files=3)),
                ["one.gguf", "two.gguf"],
            )

    def test_the_cli_fails_without_matches_when_the_file_budget_is_exceeded(self):
        def locator(_suffixes: list[str], *, depth: int | None, max_files: int | None) -> list[Path]:
            raise locate_files.FileLimitError(max_files or 0, (max_files or 0) + 1)

        output = io.StringIO()
        with redirect_stdout(output):
            status = locate_files.main([".gguf", "--max-files", "2"], locator=locator)
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] too_many_files limit=2 counted=at_least_3", output.getvalue())
        self.assertNotIn("MB", output.getvalue())

    def test_the_cli_chooses_one_bound_and_forwards_the_file_budget(self):
        seen: dict[str, object] = {}

        def locator(_suffixes: list[str], *, depth: int | None, max_files: int | None) -> list[Path]:
            seen.update(depth=depth, max_files=max_files)
            return [Path("weights.gguf")]

        with redirect_stdout(io.StringIO()):
            self.assertEqual(locate_files.main([".gguf", "--max-files", "25"], locator=locator), 0)
        self.assertEqual(seen, {"depth": None, "max_files": 25})
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            locate_files.main([".gguf", "--depth", "2", "--max-files", "10"], locator=locator)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            locate_files.main([".gguf", "--max-files", "0"], locator=locator)

    def test_main_names_a_miss_and_returns_one(self):
        output = io.StringIO()
        with redirect_stdout(output):
            status = locate_files.main([".gguf"], locator=lambda *_args, **_kwargs: [])
        self.assertEqual(status, 1)
        self.assertIn("no file under", output.getvalue())

    def test_main_prints_a_path_and_returns_zero(self):
        output = io.StringIO()
        with redirect_stdout(output):
            status = locate_files.main([".gguf"], locator=lambda *_args, **_kwargs: [Path("weights.gguf")])
        self.assertEqual(status, 0)
        self.assertIn("weights.gguf", output.getvalue())


if __name__ == "__main__":
    unittest.main()
