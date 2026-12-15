"""Comment policy: Python comments are rejected except a first-line shebang."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.checks.style import comments


class CommentPolicyTests(unittest.TestCase):
    def _issues(self, body: str) -> list[str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "module.py"
            path.write_text(body, encoding="utf-8")
            return comments._issues(path)

    def test_a_marker_comment_is_rejected(self):
        found = self._issues("# TODO: finish this\ndef value():\n    return 1\n")
        self.assertTrue(any("comment" in issue for issue in found))

    def test_prose_that_explains_why_is_rejected(self):
        body = "# - a frozen child holds the pipe open, so the stage ends here\ndef value():\n    return 1\n"
        self.assertTrue(any("comment" in issue for issue in self._issues(body)))

    def test_a_banner_rule_is_rejected(self):
        found = self._issues("# ======================\n\ndef value():\n    return 1\n")
        self.assertTrue(any("comment" in issue for issue in found))

    def test_commented_out_code_is_rejected(self):
        found = self._issues("# value = compute(2)\n\ndef value():\n    return 1\n")
        self.assertTrue(any("comment" in issue for issue in found))

    def test_inline_comments_are_rejected(self):
        found = self._issues("def value():\n    return 1  # why\n")
        self.assertTrue(any("comment" in issue for issue in found))

    def test_a_first_line_shebang_is_allowed(self):
        self.assertEqual(self._issues("#!/usr/bin/env python3\n\ndef value():\n    return 1\n"), [])

    def test_a_shebang_after_line_one_is_rejected(self):
        found = self._issues("\ndef value():\n    return 1\n#!not a shebang\n")
        self.assertTrue(any("comment" in issue for issue in found))

    def test_a_docstring_is_not_a_comment(self):
        self.assertEqual(self._issues('"""Module docs."""\n\ndef value():\n    """Why."""\n    return 1\n'), [])


if __name__ == "__main__":
    unittest.main()
