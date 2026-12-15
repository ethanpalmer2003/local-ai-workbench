"""Typing casts fail outside the tests tree, while ctypes casts and fixture doubles stay allowed."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.config import project_config as project_cfg
from scripts.review.checks import source_findings, type_casts


def sample(source: str) -> Path:
    folder = Path(tempfile.mkdtemp())
    path = folder / "sample.py"
    path.write_text(source, encoding="utf-8")
    return path


class TypeCastTests(unittest.TestCase):
    def test_an_imported_cast_is_reported(self):
        path = sample("from typing import cast\n\nvalue = cast(int, object())\n")
        self.assertEqual(len(type_casts._type_casts(path)), 1)

    def test_an_aliased_cast_is_reported(self):
        path = sample("from typing import cast as narrow\n\nvalue = narrow(int, object())\n")
        self.assertEqual(len(type_casts._type_casts(path)), 1)

    def test_a_qualified_cast_is_reported(self):
        path = sample("import typing as checker\n\nvalue = checker.cast(int, object())\n")
        self.assertEqual(len(type_casts._type_casts(path)), 1)

    def test_a_ctypes_cast_is_allowed(self):
        path = sample("import ctypes\n\nvalue = ctypes.cast(pointer, ctypes.c_void_p)\n")
        self.assertEqual(type_casts._type_casts(path), [])

    def test_a_local_function_named_cast_is_allowed(self):
        path = sample("def cast(value):\n    return value\n\nvalue = cast(1)\n")
        self.assertEqual(type_casts._type_casts(path), [])

    def test_the_tests_tree_is_exempt(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            case = root / "scripts" / "tests" / "cases" / "sample.py"
            case.parent.mkdir(parents=True)
            case.write_text("from typing import cast\n\nvalue = cast(int, object())\n", encoding="utf-8")
            with (
                patch.object(project_cfg, "BASE_DIR", root),
                patch.object(source_findings, "maintained_files", return_value=[case]),
            ):
                self.assertEqual(type_casts._findings(), [])

    def test_a_code_file_under_the_root_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            case = root / "scripts" / "sample.py"
            case.parent.mkdir(parents=True)
            case.write_text("from typing import cast\n\nvalue = cast(int, object())\n", encoding="utf-8")
            with (
                patch.object(project_cfg, "BASE_DIR", root),
                patch.object(source_findings, "maintained_files", return_value=[case]),
            ):
                self.assertEqual(len(type_casts._findings()), 1)


if __name__ == "__main__":
    unittest.main()
