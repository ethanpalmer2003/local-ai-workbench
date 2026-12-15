"""Deep call chains of repo-defined functions fail the gate. Idiomatic wrappers never count."""

import contextlib
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.review.checks.style.nested_calls import _candidates, main


def _sample(source: str) -> tuple[TemporaryDirectory[str], Path]:
    temporary = TemporaryDirectory()
    path = Path(temporary.name) / "sample.py"
    path.write_text(source, encoding="utf-8")
    return temporary, path


class NestedCallTests(unittest.TestCase):
    def test_a_three_deep_chain_of_defined_functions_is_listed(self):
        source = (
            "def innermost(value):\n    return value\n"
            "def middle(value):\n    return value\n"
            "def outer(value):\n    return value\n"
            "result = outer(middle(innermost(1)))\n"
        )
        with _sample(source)[0] as folder:
            found = _candidates(Path(folder) / "sample.py")
        self.assertEqual(found, [(7, "outer -> middle -> innermost")])

    def test_idiomatic_wrappers_do_not_make_a_chain(self):
        source = "result = print(str(len(str(1))))\n"
        with _sample(source)[0] as folder:
            self.assertEqual(_candidates(Path(folder) / "sample.py"), [])

    def test_undefined_inner_calls_do_not_count(self):
        source = "def outer(value):\n    return value\nresult = outer(mystery(innermost(1)))\n"
        with _sample(source)[0] as folder:
            self.assertEqual(_candidates(Path(folder) / "sample.py"), [])

    def test_two_deep_is_not_a_chain(self):
        source = "def inner(value):\n    return value\ndef outer(value):\n    return value\nresult = outer(inner(1))\n"
        with _sample(source)[0] as folder:
            self.assertEqual(_candidates(Path(folder) / "sample.py"), [])

    def test_main_fails_on_a_candidate(self):
        source = (
            "def innermost(value):\n    return value\n"
            "def middle(value):\n    return value\n"
            "def outer(value):\n    return value\n"
            "result = outer(middle(innermost(1)))\n"
        )
        output = io.StringIO()
        with _sample(source)[0] as folder:
            path = Path(folder) / "sample.py"
            with contextlib.redirect_stdout(output):
                self.assertEqual(main([str(path)]), 1)
        self.assertIn("candidate", output.getvalue())
        self.assertIn("[FAIL]", output.getvalue())
