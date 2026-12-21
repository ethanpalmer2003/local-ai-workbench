"""Prose economy limits sentences, paragraphs, wrapped lines and duplicate prose."""

import unittest

from scripts.review.checks.prose import prose_economy


class MarkdownTests(unittest.TestCase):
    def test_sentence_at_the_limit_passes_and_one_word_over_fails(self):
        allowed = "# Title\n\n" + " ".join(["go"] * 30) + ".\n"
        self.assertEqual(prose_economy._markdown_issues("notes/doc.md", allowed), [])
        over = prose_economy._markdown_issues("notes/doc.md", "# Title\n\n" + " ".join(["go"] * 31) + ".\n")
        self.assertEqual(len(over), 1)
        self.assertIn("sentence has 31 words, limit 30", over[0])

    def test_paragraph_at_the_limit_passes_and_one_word_over_fails(self):
        allowed = "# Title\n\n" + "\n".join(" ".join(["word"] * 20) + "." for _ in range(5)) + "\n"
        self.assertEqual(prose_economy._markdown_issues("notes/doc.md", allowed), [])
        paragraph = "\n".join(" ".join(["word"] * 20) + "." for _ in range(7))
        issues = prose_economy._markdown_issues("notes/doc.md", "# Title\n\n" + paragraph + "\n")
        self.assertTrue(any("paragraph has 140 words, limit 100" in issue for issue in issues), issues)

    def test_a_long_paragraph_line_is_reported_and_inline_code_is_ignored(self):
        text = "# Title\n\n" + " ".join(["word"] * 30) + ".\n"
        issues = prose_economy._markdown_issues("notes/doc.md", text)
        self.assertTrue(any("characters, limit 120; wrap the prose" in issue for issue in issues), issues)
        code_only = "# Title\n\n`" + "x" * 150 + "`\n"
        self.assertEqual(prose_economy._markdown_issues("notes/doc.md", code_only), [])

    def test_list_items_are_separate_units(self):
        text = "# Title\n\n- " + " ".join(["word"] * 20) + ".\n- " + " ".join(["word"] * 20) + ".\n"
        self.assertEqual(prose_economy._markdown_issues("notes/doc.md", text), [])

    def test_a_list_item_over_the_list_limit_fails(self):
        item = "\n".join(" ".join(["word"] * 20) + "." for _ in range(4))
        issues = prose_economy._markdown_issues("notes/doc.md", "# Title\n\n- " + item + "\n")
        self.assertTrue(any("list item has 80 words, limit 60" in issue for issue in issues), issues)


class BaselineTests(unittest.TestCase):
    def test_sentence_findings_at_or_under_the_baseline_are_accepted(self):
        by_file = {"a.md": ["a.md:1: first", "a.md:2: second"], "b.md": ["b.md:1: only"]}
        accepted = prose_economy._over_baseline(by_file, {"a.md": 2})
        self.assertEqual(accepted, ["b.md:1: only"])

    def test_a_file_over_its_baseline_reports_every_issue(self):
        by_file = {"a.md": ["a.md:1: first", "a.md:2: second"]}
        accepted = prose_economy._over_baseline(by_file, {"a.md": 1})
        self.assertEqual(accepted, ["a.md:1: first", "a.md:2: second"])


class YamlAndCliTests(unittest.TestCase):
    def test_yaml_scalar_sentences_use_the_sentence_limit(self):
        text = "description: " + " ".join(["word"] * 36) + ".\nkey: plain\n"
        found = prose_economy._yaml_issues("scripts/config/x.yaml", text)
        self.assertEqual(len(found), 1)
        self.assertIn("sentence has 36 words, limit 30", found[0])
        self.assertEqual(prose_economy._yaml_issues("scripts/config/x.yaml", "key: plain\n"), [])

    def test_cli_help_over_the_word_limit_is_reported(self):
        text = 'parser.add_argument("--x", help="' + " ".join(["word"] * 26) + '")\n'
        found = prose_economy._cli_issues("scripts/tool.py", text)
        self.assertEqual(len(found), 1)
        self.assertIn("CLI text has 26 words, limit 25", found[0])
        short = 'parser.add_argument("--x", help="' + " ".join(["word"] * 20) + '")\n'
        self.assertEqual(prose_economy._cli_issues("scripts/tool.py", short), [])
        doc = "ArgumentParser(description=__doc__)\n"
        self.assertEqual(prose_economy._cli_issues("scripts/tool.py", doc), [])


class DuplicateTests(unittest.TestCase):
    def test_a_sentence_repeated_across_documents_is_reported(self):
        sentence = "This repeated sentence carries enough words to be checked."
        documents = [("a.md", "# A\n\n" + sentence + "\n"), ("b.md", "# B\n\n" + sentence + "\n")]
        found = prose_economy._duplicate_issues(documents)
        self.assertEqual(len(found), 1)
        self.assertIn("duplicate sentence of a.md:3", found[0])

    def test_distinct_sentences_pass(self):
        documents = [
            ("a.md", "# A\n\nThe first document states one distinct sentence here.\n"),
            ("b.md", "# B\n\nA second document states a different sentence for the reader.\n"),
        ]
        self.assertEqual(prose_economy._duplicate_issues(documents), [])

    def test_a_repeated_paragraph_built_from_short_sentences_is_reported(self):
        paragraph = (
            "One two three four five. Six words make another short sentence. Seven words make a third short one."
        )
        documents = [("a.md", "# A\n\n" + paragraph + "\n"), ("b.md", "# B\n\n" + paragraph + "\n")]
        found = prose_economy._duplicate_issues(documents)
        self.assertTrue(any("duplicate paragraph of a.md:3" in item for item in found), found)


if __name__ == "__main__":
    unittest.main()
