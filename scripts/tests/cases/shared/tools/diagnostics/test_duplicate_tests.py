"""The duplicate-test report ranks file pairs by shared blocks and names the clone total."""

import unittest

from scripts.tools.diagnostics import duplicate_tests


class DuplicateTestsReportTests(unittest.TestCase):
    def test_summarize_ranks_pairs_worst_first(self):
        data = {
            "statistics": {"total": {"clones": 4}},
            "duplicates": [
                {"firstFile": {"name": "tests/cases/a.py"}, "secondFile": {"name": "tests/cases/b.py"}},
                {"firstFile": {"name": "tests/cases/a.py"}, "secondFile": {"name": "tests/cases/b.py"}},
                {"firstFile": {"name": "tests/cases/c.py"}, "secondFile": {"name": "tests/cases/d.py"}},
            ],
        }
        lines = duplicate_tests.summarize(data)
        self.assertEqual(lines[0], "scripts/tests/cases/a.py|scripts/tests/cases/b.py: 2 block(s)")
        self.assertEqual(lines[1], "scripts/tests/cases/c.py|scripts/tests/cases/d.py: 1 block(s)")
        self.assertEqual(lines[2], "4 clone(s) in 2 pair(s); prune by hand with a stated reason")

    def test_summarize_a_clean_tree_names_zero_pairs(self):
        lines = duplicate_tests.summarize({"statistics": {"total": {"clones": 0}}, "duplicates": []})
        self.assertEqual(lines, ["0 clone(s) in 0 pair(s); prune by hand with a stated reason"])


if __name__ == "__main__":
    unittest.main()
