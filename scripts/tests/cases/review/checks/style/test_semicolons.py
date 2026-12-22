"""The semicolon fix rewrites prose semicolons and leaves code as data."""

import unittest

from scripts.review.checks.style import semicolons


class FixTests(unittest.TestCase):
    def test_a_markdown_prose_semicolon_becomes_a_period(self):
        text = "# Title\n\nOne clause; another clause.\n"
        self.assertEqual(semicolons._fix_text("notes/doc.md", text), "# Title\n\nOne clause. another clause.\n")

    def test_inline_code_keeps_its_semicolon(self):
        text = "# Title\n\n`a;b`; prose; more.\n"
        self.assertEqual(semicolons._fix_text("notes/doc.md", text), "# Title\n\n`a;b`. prose. more.\n")

    def test_a_fenced_block_keeps_its_semicolon(self):
        text = "# Title\n\n```\na;b\n```\n\nProse; here.\n"
        self.assertEqual(semicolons._fix_text("notes/doc.md", text), "# Title\n\n```\na;b\n```\n\nProse. here.\n")

    def test_a_python_docstring_semicolon_is_split_and_a_string_is_data(self):
        text = '"""Doc; prose."""\n\nvalue = "a;b"\n'
        self.assertEqual(semicolons._fix_text("scripts/x.py", text), '"""Doc. prose."""\n\nvalue = "a;b"\n')

    def test_a_clean_file_is_unchanged(self):
        text = "# Title\n\nPlain prose here.\n"
        self.assertEqual(semicolons._fix_text("notes/doc.md", text), text)


if __name__ == "__main__":
    unittest.main()
