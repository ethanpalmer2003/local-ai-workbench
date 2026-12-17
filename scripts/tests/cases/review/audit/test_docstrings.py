"""The docstring audit rejects overlong docstrings and orphan single-line paragraphs."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.audit import docstrings


def _issues(text: str, label: str = "module") -> list[str]:
    return docstrings._findings(docstrings.Docstring("sample.py", 1, label, text))


class DocstringAuditTests(unittest.TestCase):
    def test_long_sentences_match_the_docstring_limit(self):
        allowed = " ".join(["word"] * 35) + "."
        self.assertEqual(_issues(allowed), [])
        found = _issues(" ".join(["word"] * 36) + ".")
        self.assertEqual(len(found), 1)
        self.assertIn("docstring sentence has 36 words, limit 35", found[0])

    def test_ninety_nine_words_pass_and_one_hundred_fail(self):
        sentences = [" ".join(["word"] * 10) + "." for _ in range(9)] + [" ".join(["word"] * 9) + "."]
        allowed = " ".join(sentences)
        self.assertEqual(_issues(allowed), [])
        sentences[-1] = " ".join(["word"] * 10) + "."
        found = _issues(" ".join(sentences))
        self.assertEqual(len(found), 1)
        self.assertIn("has 100 words, limit 99", found[0])

    def test_lowercase_fragment_after_the_summary_is_an_orphan(self):
        found = _issues("Summary sentence.\n\nlowercase fragment after the summary\n")
        self.assertEqual(len(found), 1)
        self.assertIn("orphan paragraph: lowercase fragment", found[0])

    def test_unpunctuated_post_first_line_is_an_orphan(self):
        found = _issues("Summary sentence.\n\nCapitalized line without an ending\n")
        self.assertEqual(len(found), 1)
        self.assertIn("orphan paragraph", found[0])

    def test_complete_single_line_description_is_allowed(self):
        self.assertEqual(_issues("Summary sentence.\n\nA complete description sentence.\n"), [])

    def test_structural_single_line_paragraphs_are_allowed(self):
        text = "Summary sentence.\n\n- one list item\n\n## heading\n\n| a | b |\n\n```\ncode\n```\n\n---\n"
        self.assertEqual(_issues(text), [])

    def test_a_single_line_docstring_has_no_orphan(self):
        self.assertEqual(_issues("A standalone summary sentence."), [])

    def test_scan_reads_a_python_file_and_labels_nested_docstrings(self):
        source = '"""Module summary."""\n\n\ndef f():\n    """Function summary."""\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text(source, encoding="utf-8")
            parsed = list(docstrings._docstrings(path))
            found = docstrings._scan([path])
        self.assertEqual([item.label for item in parsed], ["module", "function f"])
        self.assertEqual(found, [])

    def test_a_python_file_with_an_orphan_reports_its_function_label(self):
        source = '"""Module summary."""\n\n\ndef f():\n    """Summary.\n\n    stray fragment\n    """\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text(source, encoding="utf-8")
            found = docstrings._scan([path])
        self.assertEqual(len(found), 1)
        self.assertIn("function f docstring orphan paragraph: stray fragment", found[0])


if __name__ == "__main__":
    unittest.main()
