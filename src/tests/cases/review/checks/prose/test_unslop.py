"""Deterministic prose rules: scan prose only, and report each stable rule id."""

import unittest

from src.review.checks.prose import unslop


class UnslopTests(unittest.TestCase):
    def test_markdown_skips_fences_and_inline_code(self):
        text = "```\nCrucial text in a fence.\n```\nA line with `leverage` inline.\nThe crucial text stays visible."
        found = unslop._findings("docs/x.md", text)
        self.assertEqual([(line, rule) for line, rule, _name, _text in found], [(5, 7)])

    def test_python_scans_docstrings_and_comments_not_strings(self):
        text = '"""A crucial docstring."""\nVALUE = "leverage"\n# A pivotal comment.\n'
        found = unslop._findings("src/x.py", text)
        self.assertEqual([(line, rule) for line, rule, _name, _text in found], [(1, 7), (3, 7)])

    def test_batch_and_shell_comments_are_prose(self):
        self.assertEqual(
            [
                rule
                for _line, rule, _name, _text in unslop._findings(
                    "scripts/x.bat", "rem It is important to note this.\n"
                )
            ],
            [23],
        )
        self.assertEqual(
            [rule for _line, rule, _name, _text in unslop._findings("scripts/x.sh", "# Experts believe this.\n")], [5]
        )

    def test_yaml_scalar_lines_are_prose(self):
        found = unslop._findings("src/config/x.yaml", "description: This is crucial.\nkey: plain\n")
        self.assertEqual([(line, rule) for line, rule, _name, _text in found], [(1, 7)])

    def test_argparse_help_literals_are_prose_but_other_strings_are_not(self):
        text = 'parser.add_argument("--x", help="Leverage the existing helper.")\nVALUE = "leverage"\n'
        found = unslop._findings("src/x.py", text)
        self.assertEqual([(line, rule) for line, rule, _name, _text in found], [(1, 31)])

    def test_each_rule_has_a_matching_sample(self):
        samples = (
            (5, "Experts believe the answer."),
            (7, "This is crucial."),
            (8, "It serves as the entry point."),
            (9, "It is not just fast but also small."),
            (20, "Let me know if this helps."),
            (22, "Great, that works."),
            (23, "In order to start, run the launcher."),
            (26, "The ratchet keeps the review moving."),
            (31, "Leverage the existing helper."),
            (34, "The launcher owns the port."),
        )
        for expected, text in samples:
            with self.subTest(rule=expected):
                self.assertEqual(
                    [rule for _line, rule, _name, _text in unslop._findings("docs/x.md", text)], [expected]
                )

    def test_clean_prose_has_no_finding(self):
        self.assertEqual(unslop._findings("docs/x.md", "The launcher starts one service.\n"), [])


if __name__ == "__main__":
    unittest.main()
