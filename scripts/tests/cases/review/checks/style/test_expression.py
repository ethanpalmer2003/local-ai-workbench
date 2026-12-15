"""A condition that nests operators too deeply is reported. A call counts as one fact."""

import ast
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.review.checks.style.expression import MAX_DEPTH, _dense_lines, _nesting, _overlong_conditions


class ExpressionDepthTests(unittest.TestCase):
    def test_a_flat_condition_nests_nothing(self):
        """a chain inside one operator node is read in one pass, so it is not nesting."""
        self.assertEqual(_nesting(ast.parse("a and b", mode="eval").body), 0)
        self.assertEqual(_nesting(ast.parse("a or b or c or d", mode="eval").body), 0)

    def test_a_call_is_one_fact_whatever_it_contains(self):
        self.assertEqual(_nesting(ast.parse("any(x or y for x in items)", mode="eval").body), 0)

    def test_a_deeply_nested_condition_is_found(self):
        source = "if a or (b and (c or (d and (e or f)))):\n    pass\n"
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.py"
            path.write_text(source, encoding="utf-8")
            found = _overlong_conditions(path)
        self.assertEqual(len(found), 1)
        self.assertGreaterEqual(found[0][2], MAX_DEPTH)

    def test_a_short_condition_passes(self):
        source = "if a and (b or c):\n    pass\n"
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(_overlong_conditions(path), [])

    def test_the_limit_is_the_root_plus_two_layers(self):
        self.assertEqual(MAX_DEPTH, 3)
        two_layers = ast.parse("a and (b or (c and d))", mode="eval").body
        three_layers = ast.parse("a and (b or (c and (d or e)))", mode="eval").body
        self.assertEqual(_nesting(two_layers), 2)
        self.assertEqual(_nesting(three_layers), 3)

    def test_a_dense_line_outside_fstrings_is_found(self):
        source = "value = " + " + ".join(["item"] * 40) + "\n"
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.py"
            path.write_text(source, encoding="utf-8")
            found = _dense_lines(path)
        self.assertEqual(len(found), 1)
        self.assertGreater(found[0][2], 30)

    def test_a_table_row_fstring_line_passes(self):
        parts = " ".join("{" + name + "}" for name in ("alpha", "beta", "gamma", "delta", "epsilon", "zeta"))
        source = f'row = f"| {parts} |"\n'
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(_dense_lines(path), [])
