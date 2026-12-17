"""Test coupling check: mock-call assertions, patched internals and VM helper calls."""

import contextlib
import io
import unittest

from scripts.review.tools import test_coupling


class TestCouplingTests(unittest.TestCase):
    def test_signal_patterns_count_on_each_line(self):
        text = "\n".join(
            [
                "mock.assert_" + "called_once_with(1)",
                "with patch." + "object(module, 'fn'):",
                "vm.run" + "InContext('private()', ctx)",
                "",
            ]
        )
        counts = test_coupling._counts(text)
        self.assertEqual(counts["mock-call"], 1)
        self.assertEqual(counts["patch-internal"], 1)
        self.assertEqual(counts["vm-internal"], 1)

    def test_behavior_only_test_has_no_signal(self):
        text = "result = service.run(input)\nself.assertEqual(result, expected)\n"
        self.assertEqual(sum(test_coupling._counts(text).values()), 0)

    def test_a_file_above_the_baseline_is_flagged(self):
        findings = test_coupling._findings({"scripts/tests/x.py": 3}, {"scripts/tests/x.py": 2})
        self.assertEqual(len(findings), 1)
        self.assertIn("baseline 2", findings[0])

    def test_a_file_within_the_baseline_is_clean(self):
        self.assertEqual(test_coupling._findings({"scripts/tests/x.py": 2}, {"scripts/tests/x.py": 2}), [])

    def test_the_live_tree_matches_the_reviewed_baseline(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(test_coupling.main([]), 0, output.getvalue())
        self.assertIn("[OK] test coupling", output.getvalue())


if __name__ == "__main__":
    unittest.main()
