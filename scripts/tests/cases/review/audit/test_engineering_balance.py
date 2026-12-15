"""Engineering balance: report over- and under-engineering candidates with both sides."""

import unittest
from pathlib import Path

from scripts.review.tools import engineering_balance


class EngineeringBalanceTests(unittest.TestCase):
    def test_many_cli_options_are_reported_as_an_over_candidate(self):
        source = "import argparse\nparser = argparse.ArgumentParser()\n" + "".join(
            f'parser.add_argument("--flag-{index}")\n' for index in range(engineering_balance.MANY_OPTIONS)
        )
        found = engineering_balance._candidates_for("runner.py", source)
        self.assertEqual([item.reading for item in found], ["over candidate"])
        self.assertIn("many CLI options", found[0].signal)
        self.assertTrue(found[0].pro)
        self.assertTrue(found[0].con)

    def test_a_long_function_is_reported_as_under_engineered_with_both_sides(self):
        body = "\n".join(f"    value = {index}" for index in range(70))
        source = f"def heavy():\n{body}\n    return value\n"
        found = engineering_balance._candidates_for("module.py", source)
        self.assertEqual(len(found), 1)
        self.assertIn("long function heavy", found[0].signal)
        self.assertIn("under candidate", found[0].reading)
        self.assertTrue(found[0].pro)
        self.assertTrue(found[0].con)

    def test_a_broad_handler_is_an_under_candidate(self):
        source = "def load():\n    try:\n        return 1\n    except Exception:\n        return 0\n"
        found = engineering_balance._candidates_for("module.py", source)
        self.assertEqual(len(found), 1)
        self.assertIn("broad exception handlers", found[0].signal)
        self.assertEqual(found[0].reading, "under candidate")

    def test_a_small_clear_module_has_no_candidate(self):
        source = "def load(value: int) -> int:\n    try:\n        return int(value)\n    except ValueError:\n        return 0\n"
        self.assertEqual(engineering_balance._candidates_for("module.py", source), [])

    def test_scan_accepts_relative_names_and_skips_non_python(self):
        found = engineering_balance._scan([Path("missing.py")])
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
