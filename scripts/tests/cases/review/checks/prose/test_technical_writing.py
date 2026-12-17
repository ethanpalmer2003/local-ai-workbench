"""Deterministic technical-writing rules: heading count, word bans and clipped forms."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scripts.review.checks.prose import technical_writing


class FindingsTests(unittest.TestCase):
    def test_markdown_requires_exactly_one_level_one_heading(self):
        self.assertEqual(technical_writing._findings("notes/x.md", "# Title\n\n## Section\n"), [])
        missing = technical_writing._findings("notes/x.md", "## Section\n")
        self.assertEqual([(line, kind) for line, kind, _text in missing], [(1, "single-h1")])
        extra = technical_writing._findings("notes/x.md", "# One\n\n# Two\n")
        self.assertEqual([(line, kind) for line, kind, _text in extra], [(3, "single-h1")])

    def test_a_heading_inside_a_fence_is_not_a_page_heading(self):
        text = "# Title\n```sh\n# example\n```\n"
        self.assertEqual(technical_writing._findings("notes/x.md", text), [])

    def test_prose_clipped_forms_and_vague_words_are_reported(self):
        text = (
            "# Title\n\nUse `etc.` and `(s)` inline.\n"
            "This is etc. and profile(s).\n"
            "Run it simply, easily and quickly.\n"
        )
        found = technical_writing._findings("notes/x.md", text)
        self.assertEqual(
            [(line, kind) for line, kind, _text in found],
            [(4, "etc"), (4, "optional-s"), (5, "vague-word"), (5, "vague-word")],
        )

    def test_inline_code_and_link_targets_are_not_prose(self):
        text = "# Title\n\nUse `etc.`, `(s)`, `easy` and [ref](https://example.com/quickly).\n"
        self.assertEqual(technical_writing._findings("notes/x.md", text), [])

    def test_python_docstrings_are_prose_and_string_literals_are_data(self):
        text = '"""This is easy to read."""\nVALUE = "simply etc. (s)"\n'
        found = technical_writing._findings("scripts/x.py", text)
        self.assertEqual([(line, kind) for line, kind, _text in found], [(1, "vague-word")])

    def test_batch_comments_are_prose(self):
        found = technical_writing._findings("bat/x.bat", "rem Keep it etc.\n")
        self.assertEqual([(line, kind) for line, kind, _text in found], [(1, "etc")])

    def test_yaml_scalars_and_cli_help_literals_are_prose(self):
        yaml = technical_writing._findings("scripts/config/x.yaml", "description: simply easy\n")
        self.assertEqual([(line, kind) for line, kind, _text in yaml], [(1, "vague-word")] * 2)
        cli = technical_writing._findings(
            "scripts/x.py", 'parser.add_argument("--x", help="Use etc. inline.")\nVALUE = "etc."\n'
        )
        self.assertEqual([(line, kind) for line, kind, _text in cli], [(1, "etc")])

    def test_clean_prose_has_no_finding(self):
        self.assertEqual(technical_writing._findings("notes/x.md", "# Title\n\nThe launcher starts one service.\n"), [])


class CheckTests(unittest.TestCase):
    def test_a_finding_fails_and_names_the_file_and_line(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "doc.md").write_text("# Title\nUse etc.\n", encoding="utf-8")
            stream = io.StringIO()
            with redirect_stdout(stream):
                status = technical_writing._check(root, ["doc.md"])
        self.assertEqual(status, 1)
        self.assertIn("| doc.md | 2", stream.getvalue())

    def test_a_clean_file_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "doc.md").write_text("# Title\n\nOne clear sentence.\n", encoding="utf-8")
            stream = io.StringIO()
            with redirect_stdout(stream):
                status = technical_writing._check(root, ["doc.md"])
        self.assertEqual(status, 0)
        self.assertIn("[OK] Technical writing", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
