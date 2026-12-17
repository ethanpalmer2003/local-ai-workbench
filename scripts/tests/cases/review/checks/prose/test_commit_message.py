"""Commit-message limits and prose rules refuse long, repetitive or sloppy messages."""

import unittest

from scripts.review.checks.prose import commit_message


class CommitMessageTests(unittest.TestCase):
    def test_a_concise_clean_message_passes(self):
        self.assertEqual(commit_message._findings("Fix the parser edge case\n"), [])

    def test_a_long_subject_is_reported_by_character_count(self):
        found = commit_message._findings("x" * 73 + "\n")
        self.assertEqual(len(found), 1)
        self.assertIn("subject has 73 characters, limit 72", found[0])

    def test_a_subject_over_twelve_words_is_reported(self):
        found = commit_message._findings(" ".join(["word"] * 13) + "\n")
        self.assertTrue(any("subject has 13 words, limit 12" in item for item in found), found)

    def test_a_body_over_one_hundred_twenty_words_is_reported(self):
        message = "Short subject\n\n" + " ".join(["word"] * 121) + "\n"
        found = commit_message._findings(message)
        self.assertTrue(any("body has 121 words, limit 120" in item for item in found), found)

    def test_unslop_and_technical_writing_rules_scan_the_message(self):
        self.assertTrue(any("unslop rule 31" in item for item in commit_message._findings("Leverage the helper\n")))
        self.assertTrue(any("technical-writing etc" in item for item in commit_message._findings("Use etc.\n")))

    def test_comment_lines_are_ignored(self):
        message = "Good subject\n\n# " + " ".join(["word"] * 150) + "\n"
        self.assertEqual(commit_message._findings(message), [])

    def test_an_empty_message_has_no_findings(self):
        self.assertEqual(commit_message._findings(""), [])


if __name__ == "__main__":
    unittest.main()
