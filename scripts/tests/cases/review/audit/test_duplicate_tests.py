"""The duplicate-test gate ranks repeated test pairs and fails until they are consolidated."""

import io
import unittest
from contextlib import redirect_stdout

from scripts.review.audit import duplicate_tests


class DuplicateTestsGateTests(unittest.TestCase):
    def test_findings_rank_pairs_worst_first_with_repository_paths(self):
        data = {
            "statistics": {"total": {"clones": 4}},
            "duplicates": [
                {
                    "firstFile": {"name": "shared/a.py", "start": 10, "end": 20},
                    "secondFile": {"name": "shared/b.py", "start": 5, "end": 9},
                },
                {
                    "firstFile": {"name": "shared/a.py", "start": 10, "end": 20},
                    "secondFile": {"name": "shared/b.py", "start": 5, "end": 9},
                },
                {
                    "firstFile": {"name": "shared/c.py", "start": 1, "end": 3},
                    "secondFile": {"name": "shared/d.py", "start": 4, "end": 6},
                },
            ],
        }
        findings = duplicate_tests._findings(data)
        self.assertEqual(
            findings[0], "scripts/tests/cases/shared/a.py:10-20|scripts/tests/cases/shared/b.py:5-9 (2 block(s))"
        )
        self.assertEqual(
            findings[1], "scripts/tests/cases/shared/c.py:1-3|scripts/tests/cases/shared/d.py:4-6 (1 block(s))"
        )

    def test_a_clean_tree_has_no_findings(self):
        self.assertEqual(duplicate_tests._findings({"duplicates": []}), [])

    def test_main_fails_on_a_repeated_pair_and_passes_clean(self):
        stream = io.StringIO()
        with redirect_stdout(stream):
            status = duplicate_tests.main([], scan=lambda: ["shared/a.py:10-20|shared/b.py:5-9 (1 block(s))"])
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] Test duplicates", stream.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(duplicate_tests.main([], scan=lambda: []), 0)


if __name__ == "__main__":
    unittest.main()
