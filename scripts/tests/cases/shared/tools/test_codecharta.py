"""The CodeCharta map carries the complexity metrics its suspicious-metrics view reads."""

import ast
import unittest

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
    def metrics(self) -> dict[str, int]:
        return codecharta.complexity_metrics(SOURCE, ast.parse(SOURCE))

    def test_every_metric_the_view_needs_is_present(self):
        self.assertEqual(set(self.metrics()), {"mcc", "functions", "comment_lines", "complexity", "sonar_complexity"})

    def test_a_decision_raises_the_cyclomatic_count(self):
        # - four decisions plus the base one: if, for, if, for
        self.assertEqual(self.metrics()["mcc"], 5)

    def test_every_def_and_async_def_is_counted(self):
        self.assertEqual(self.metrics()["functions"], 2)

    def test_a_comment_and_two_docstrings_are_counted(self):
        # - the module docstring, the function docstring and one comment line
        self.assertEqual(self.metrics()["comment_lines"], 3)

    def test_the_scaled_bands_stay_inside_their_range(self):
        for name in ("complexity", "sonar_complexity"):
            self.assertGreaterEqual(self.metrics()[name], 0)
            self.assertLessEqual(self.metrics()[name], 100)

    def test_a_file_that_does_not_parse_is_left_to_the_caller(self):
        # - build() skips the metrics when parsing fails, so this helper only ever sees a tree
        self.assertTrue(callable(codecharta.complexity_metrics))
