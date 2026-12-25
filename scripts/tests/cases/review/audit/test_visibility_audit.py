"""Visibility audit: only cross-module production callers justify public names."""

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scripts.review.audit import visibility_audit
from scripts.tests.shared.paths import CasePaths


def _write_tree(root: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _run(root: Path, argv: list[str]) -> tuple[int, str]:
    with redirect_stdout(io.StringIO()) as output:
        code = visibility_audit.main(argv, root=root)
    return code, output.getvalue()


class VisibilityAuditTests(unittest.TestCase):
    def _fixture(self, root: Path) -> None:
        _write_tree(
            root,
            {
                "scripts/pkg/a.py": (
                    '"""A."""\n\n'
                    '__all__ = ["exported"]\n\n\n'
                    "def public_used():\n    return 1\n\n\n"
                    "def public_attribute_used():\n    return 2\n\n\n"
                    "def internal_only():\n    return 3\n\n\n"
                    "def _private_used():\n    return 4\n\n\n"
                    "def _private_external_needed():\n    return 5\n\n\n"
                    "def exported():\n    return 6\n\n\n"
                    "def main():\n    return public_used() + _private_used() + internal_only()\n"
                ),
                "scripts/pkg/b.py": (
                    '"""B."""\n\n'
                    "from scripts.pkg.a import public_used, _private_external_needed\n\n"
                    "VALUE = (public_used, _private_external_needed)\n"
                ),
                "scripts/pkg/c.py": ('"""C."""\n\nfrom scripts.pkg import a\n\nVALUE = a.public_attribute_used\n'),
                "scripts/tests/cases/pkg/test_a.py": (
                    "from scripts.pkg.a import internal_only\n\n\ndef test_internal_only():\n    internal_only()\n"
                ),
            },
        )

    def test_public_and_private_mismatches_use_cross_module_production_callers(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            self._fixture(root)
            code, text = _run(root, [])
        self.assertEqual(code, 1)
        self.assertIn("internal_only", text)
        self.assertIn("make private", text)
        self.assertIn("no external caller, 1 test file(s)", text)
        self.assertIn("_private_external_needed", text)
        self.assertIn("make public", text)
        self.assertIn("scripts/pkg/b.py", text)
        self.assertNotIn("public_used", text)
        self.assertNotIn("public_attribute_used", text)
        self.assertNotIn("_private_used", text)
        self.assertNotIn("exported", text)
        self.assertIn("public=5 private=2", text)
        self.assertIn("make_private=1 make_public=1", text)
        self.assertIn("[FAIL] Visibility:", text)

    def test_reexports_and_dynamic_loaders_count_as_production_callers(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            _write_tree(
                root,
                {
                    "scripts/pkg/a.py": (
                        '"""A."""\n\ndef reexported():\n    return 1\n\n\ndef dynamic_used():\n    return 2\n'
                    ),
                    "scripts/pkg/api.py": '"""API."""\n\nfrom scripts.pkg.a import reexported as reexported\n',
                    "scripts/pkg/d.py": (
                        '"""D."""\n\n'
                        'VALUE = _load("scripts.pkg.a").dynamic_used\n'
                        'ALIAS = _load("scripts.pkg.a")\n'
                        "OTHER = ALIAS.dynamic_used\n"
                    ),
                },
            )
            code, text = _run(root, [])
        self.assertEqual(code, 0)
        self.assertIn("mismatches=0", text)
        self.assertNotIn("reexported", text)
        self.assertNotIn("dynamic_used", text)

    def test_escaped_module_objects_keep_public_functions(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            _write_tree(
                root,
                {
                    "scripts/pkg/plugin.py": '"""P."""\n\ndef ready():\n    return True\n',
                    "scripts/pkg/user.py": ('"""U."""\n\nfrom scripts.pkg import plugin\n\nSELECTED = [plugin]\n'),
                },
            )
            code, text = _run(root, [])
        self.assertEqual(code, 0)
        self.assertIn("mismatches=0", text)
        self.assertNotIn("plugin", text)

    def test_public_without_callers_is_a_warning_not_a_failure(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            _write_tree(
                root, {"scripts/pkg/a.py": '"""A."""\n\n\ndef unused():\n    return 1\n\n\ndef main():\n    return 0\n'}
            )
            code, text = _run(root, [])
        self.assertEqual(code, 0)
        self.assertIn("[WARN] Visibility:", text)
        self.assertIn("unused", text)
        self.assertIn("make_private=1 make_public=0", text)

    def test_path_filter_narrows_rows_and_missing_path_fails(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            self._fixture(root)
            code, text = _run(root, ["scripts/pkg/b.py"])
            missing_code, missing_text = _run(root, ["scripts/pkg/gone.py"])
        self.assertEqual(code, 0)
        self.assertIn("mismatches=0", text)
        self.assertNotIn("make private", text)
        self.assertEqual(missing_code, 1)
        self.assertIn("no such path", missing_text)


if __name__ == "__main__":
    unittest.main()
