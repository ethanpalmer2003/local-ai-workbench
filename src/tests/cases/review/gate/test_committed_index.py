"""The committed index carries every import it names, and nothing an ignore rule covers."""

import ast
import subprocess
import unittest
from pathlib import Path

from src.review.checks import layout, layout_index
from src.tests.shared.model_free import fixture_processes
from src.tests.shared.paths import CasePaths


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", "-C", str(root), *arguments], check=True, capture_output=True)


class ResolveTests(unittest.TestCase):
    def test_a_module_file_a_package_and_a_namespace_package_all_resolve(self):
        indexed = frozenset({"src/a.py", "src/b/__init__.py", "src/c/mod.py"})
        self.assertTrue(layout_index._resolves_module("src.a", indexed))
        self.assertTrue(layout_index._resolves_module("src.b", indexed))
        self.assertTrue(layout_index._resolves_module("src.c", indexed))
        self.assertFalse(layout_index._resolves_module("src.missing", indexed))

    def test_only_absolute_src_imports_are_read(self):
        tree = ast.parse("import src.a as x\nfrom src.b.c import value\nfrom . import sibling\nimport os\n")
        self.assertEqual(layout_index._imported_modules(tree), {"src.a", "src.b.c"})


class IndexConsistencyTests(unittest.TestCase):
    @fixture_processes()
    def test_an_import_the_index_lacks_is_reported(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            _git(root, "init", "-q")
            (root / "a.py").write_text("from src.nothere import thing\n", encoding="utf-8")
            _git(root, "add", "a.py")
            issues = layout.index_issues(root)
        self.assertEqual(issues, ["a.py: imports src.nothere, which the index does not carry"])

    @fixture_processes()
    def test_an_import_the_index_carries_is_accepted(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            _git(root, "init", "-q")
            (root / "src").mkdir()
            (root / "src/__init__.py").write_text("", encoding="utf-8")
            (root / "a.py").write_text("from src import settings\n", encoding="utf-8")
            _git(root, "add", ".")
            issues = layout.index_issues(root)
        self.assertEqual(issues, [])

    @fixture_processes()
    def test_a_forced_file_under_an_ignored_path_is_reported(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            _git(root, "init", "-q")
            (root / ".gitignore").write_text("*.log\n", encoding="utf-8")
            (root / "run.log").write_text("state\n", encoding="utf-8")
            _git(root, "add", ".gitignore")
            _git(root, "add", "-f", "run.log")
            issues = layout.index_issues(root)
        self.assertEqual(issues, ["run.log: indexed but matches an ignore rule; never force it in"])


if __name__ == "__main__":
    unittest.main()
