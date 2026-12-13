"""Minimality: probes repeat at most twice, benchmarks at most five, big groups need a subset selector."""

import unittest
from pathlib import Path

from scripts.tools.diagnostics import minimality_audit


class MinimalityAuditTests(unittest.TestCase):
    def test_a_probe_above_two_repeats_is_flagged(self):
        text = 'parser.add_argument("--repeats", type=int, default=4)'
        found = minimality_audit.findings_for(Path("tests/cases/probes/x.py"), text)
        self.assertEqual(len(found), 1)
        self.assertIn("exceeds the probes limit of 2", found[0])

    def test_a_benchmark_at_five_repeats_is_clean(self):
        text = 'parser.add_argument("--repeats", type=int, default=5)'
        self.assertEqual(minimality_audit.findings_for(Path("benchmarks/x/runner.py"), text), [])

    def test_a_large_group_without_a_subset_selector_is_flagged(self):
        text = (
            "def setting_cases(group):\n"
            "    if group == 'flags':\n"
            "        return [('a', []), ('b', []), ('c', []), ('d', []), ('e', [])]\n"
        )
        found = minimality_audit.findings_for(Path("benchmarks/x/screen.py"), text)
        self.assertEqual(len(found), 1)
        self.assertIn("group flags runs 5 cases with no subset selector", found[0])

    def test_a_large_group_with_an_only_selector_is_clean(self):
        text = (
            "def setting_cases(group):\n"
            "    if group == 'flags':\n"
            "        return [('a', []), ('b', []), ('c', []), ('d', []), ('e', [])]\n"
            "parser.add_argument('--only')\n"
        )
        self.assertEqual(minimality_audit.findings_for(Path("benchmarks/x/screen.py"), text), [])


if __name__ == "__main__":
    unittest.main()
