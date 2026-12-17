"""The skip policy gate requires every test skip to carry an explicit non-empty reason."""

import unittest

from scripts.review.checks import skip_policy


class SkipPolicyTests(unittest.TestCase):
    def test_reasons_on_skip_calls_pass(self):
        source = (
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_one(self):\n"
            "        self.skipTest('weights absent')\n"
            "    @unittest.skipUnless(True, 'Windows only')\n"
            "    def test_two(self):\n"
            "        pass\n"
        )
        self.assertEqual(skip_policy._source_issues("sample.py", source), [])

    def test_missing_and_empty_reasons_are_reported(self):
        source = (
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_one(self):\n"
            "        self.skipTest()\n"
            "    @unittest.skipUnless(True, '')\n"
            "    def test_two(self):\n"
            "        pass\n"
        )
        found = skip_policy._source_issues("sample.py", source)
        self.assertEqual(len(found), 2)
        self.assertIn("skipTest needs a non-empty skip reason", found[0][2])
        self.assertIn("skipUnless needs a non-empty skip reason", found[1][2])

    def test_raised_skip_test_requires_a_reason(self):
        missing = "import unittest\nraise unittest.SkipTest()\n"
        found = skip_policy._source_issues("sample.py", missing)
        self.assertEqual(len(found), 1)
        self.assertIn("SkipTest needs a non-empty skip reason", found[0][2])
        self.assertEqual(skip_policy._source_issues("sample.py", "raise unittest.SkipTest('weights absent')\n"), [])

    def test_unrelated_skip_method_is_not_flagged(self):
        source = "class Queue:\n    def skip(self, item):\n        return item\n"
        self.assertEqual(skip_policy._source_issues("sample.py", source), [])

    def test_the_repository_has_no_unexplained_skips(self):
        self.assertEqual(skip_policy._scan(), [])


if __name__ == "__main__":
    unittest.main()
