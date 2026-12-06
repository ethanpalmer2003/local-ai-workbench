"""A Markdown table row has as many cells as its header, so a merged row cannot hide an entry."""

import unittest

from scripts.review.checks import docs


class TableTests(unittest.TestCase):
    def test_a_merged_pair_of_rows_is_refused(self):
        text = "| A | B |\n| --- | --- |\n| one | two || three | four |\n"
        issues = docs.table_issues("notes/X.md", text)
        self.assertIn("notes/X.md:3", issues[0])
        self.assertIn("header has 2", issues[0])

    def test_a_short_row_is_refused(self):
        text = "| A | B | C |\n| --- | --- | --- |\n| one | two |\n"
        self.assertEqual(len(docs.table_issues("notes/X.md", text)), 1)

    def test_a_matching_table_passes(self):
        text = "| A | B |\n| --- | --- |\n| one | two |\n| three | four |\n"
        self.assertEqual(docs.table_issues("notes/X.md", text), [])

    def test_a_table_inside_a_fence_is_data(self):
        text = "```\n| A | B |\n| one | two | three |\n```\n"
        self.assertEqual(docs.table_issues("notes/X.md", text), [])

    def test_two_tables_are_judged_against_their_own_headers(self):
        text = "| A | B |\n| --- | --- |\n| one | two |\n\ntext\n\n| A | B | C |\n| --- | --- | --- |\n| one | two | three |\n"
        self.assertEqual(docs.table_issues("notes/X.md", text), [])
