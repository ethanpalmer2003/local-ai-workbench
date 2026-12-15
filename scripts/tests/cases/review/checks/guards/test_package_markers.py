"""Package markers: an `__init__.py` is a docstring and nothing else."""

import unittest
from pathlib import Path

from scripts.review.audit import package_markers
from scripts.tests.shared.paths import CasePaths


class PackageMarkerTests(unittest.TestCase):
    def _write(self, root: Path, body: str) -> Path:
        folder = root / "pkg"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "__init__.py"
        path.write_text(body, encoding="utf-8")
        return path

    def test_a_docstring_only_marker_is_clean(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._write(Path(folder), '"""A package."""\n')
            self.assertEqual(package_markers._issues(path), [])

    def test_a_code_carrying_marker_fails_at_its_line(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._write(Path(folder), '"""A package."""\n\nVALUE = 1\n')
            found = package_markers._issues(path)
            self.assertEqual(len(found), 1)
            self.assertIn(":3:", found[0])

    def test_a_marker_without_a_docstring_fails_on_its_first_statement(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._write(Path(folder), "VALUE = 1\n")
            self.assertEqual(len(package_markers._issues(path)), 1)

    def test_an_empty_marker_is_clean(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = self._write(Path(folder), "")
            self.assertEqual(package_markers._issues(path), [])

    def test_targets_walks_folders_for_markers_only(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            marker = self._write(root, '"""A package."""\n')
            (root / "pkg" / "module.py").write_text("VALUE = 1\n", encoding="utf-8")
            self.assertEqual(package_markers._targets([str(root)]), [marker])


if __name__ == "__main__":
    unittest.main()
