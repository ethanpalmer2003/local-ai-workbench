"""Line removals: a filter that removes the wrong count refuses instead of silently keeping its lines."""

import unittest

from scripts.shared.io.lines import count_matching, remove_matching_lines


class LineRemovalTests(unittest.TestCase):
    def test_removing_the_expected_count_keeps_the_rest(self):
        kept, removed = remove_matching_lines(
            ['"a",\n', '"keep",\n', '"b",\n'],
            lambda line: line.startswith('"a"') or line.startswith('"b"'),
            expected_removed=2,
            label="labels.py",
        )
        self.assertEqual(kept, ['"keep",\n'])
        self.assertEqual(removed, 2)

    def test_a_count_that_moved_since_the_scan_refuses(self):
        with self.assertRaisesRegex(ValueError, "labels.py: expected to remove 2 line\\(s\\), removed 1"):
            remove_matching_lines(
                ['"a",\n', '"keep",\n'], lambda line: line.startswith('"a"'), expected_removed=2, label="labels.py"
            )

    def test_removing_nothing_when_nothing_was_expected(self):
        kept, removed = remove_matching_lines(["keep\n"], lambda line: False, expected_removed=0)
        self.assertEqual(kept, ["keep\n"])
        self.assertEqual(removed, 0)

    def test_count_matching_counts_without_removing(self):
        self.assertEqual(count_matching(["a\n", "b\n", "a\n"], lambda line: line == "a\n"), 2)


if __name__ == "__main__":
    unittest.main()
