"""The CodeCharta map carries the complexity metrics its suspicious-metrics view reads."""

import ast
import unittest
from typing import Any

from scripts.review.lists import codecharta

SOURCE = '''"""Module docstring line."""

# - a comment


def one(value: int) -> int:
    """Docstring in a function."""
    if value:
        return value
    for _ in range(3):
        value += 1
    return value


def two(rows: list[int]) -> int:
    total = 0
    for row in rows:
        if row > 0:
            total += row
    return total
'''


class MetricTests(unittest.TestCase):
    def metrics(self) -> dict[str, Any]:
        return codecharta.complexity_metrics(SOURCE, ast.parse(SOURCE))

    def test_every_metric_the_parser_defines_is_present(self):
        self.assertEqual(
            set(self.metrics()),
            {
                "loc",
                "rloc",
                "complexity",
                "logic_complexity",
                "comment_lines",
                "number_of_functions",
                "long_method",
                "long_parameter_list",
                "excessive_comments",
                "sonar_code_smells",
                "max_complexity_per_function",
                "comment_ratio",
            },
        )

    def test_complexity_counts_paths_and_definitions(self):
        # - four decisions, plus one path per definition (two functions)
        self.assertEqual(self.metrics()["complexity"], 6)

    def test_logic_complexity_leaves_the_definitions_out(self):
        self.assertEqual(self.metrics()["logic_complexity"], 4)

    def test_real_lines_exclude_comments_and_docstrings(self):
        # - 20 lines: 3 comment or docstring lines, 5 blank, so 12 hold code
        self.assertEqual(self.metrics()["loc"], 20)
        self.assertEqual(self.metrics()["rloc"], 12)

    def test_every_def_is_counted_as_a_function(self):
        self.assertEqual(self.metrics()["number_of_functions"], 2)

    def test_a_comment_and_the_two_docstrings_are_counted(self):
        self.assertEqual(self.metrics()["comment_lines"], 3)

    def test_the_smell_metrics_use_the_parser_thresholds(self):
        metrics = self.metrics()
        self.assertEqual(metrics["long_method"], 0)
        self.assertEqual(metrics["long_parameter_list"], 0)
        self.assertEqual(metrics["excessive_comments"], 0)

    def test_comment_ratio_is_comments_over_real_lines(self):
        self.assertAlmostEqual(self.metrics()["comment_ratio"], 0.25, places=2)

    def test_code_smells_sum_the_three_smell_counts(self):
        metrics = self.metrics()
        self.assertEqual(
            metrics["sonar_code_smells"],
            metrics["long_method"] + metrics["long_parameter_list"] + metrics["excessive_comments"],
        )

    def test_max_complexity_per_function_reads_one_body(self):
        # - `one` holds two decisions, `two` holds two, so the max is 2
        self.assertEqual(self.metrics()["max_complexity_per_function"], 2)
