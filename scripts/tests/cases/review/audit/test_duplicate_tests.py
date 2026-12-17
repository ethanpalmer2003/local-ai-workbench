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
                {"firstFile": {"name": "shared/a.py"}, "secondFile": {"name": "shared/b.py"}},
                {"firstFile": {"name": "shared/a.py"}, "secondFile": {"name": "shared/b.py"}},
                {"firstFile": {"name": "shared/c.py"}, "secondFile": {"name": "shared/d.py"}},
            ],
        }
        findings = duplicate_tests._findings(data)
        self.assertEqual(findings[0], "scripts/tests/cases/shared/a.py|scripts/tests/cases/shared/b.py: 2 block(s)")
        self.assertEqual(findings[1], "scripts/tests/cases/shared/c.py|scripts/tests/cases/shared/d.py: 1 block(s)")

    def test_a_clean_tree_has_no_findings(self):
        self.assertEqual(duplicate_tests._findings({"duplicates": []}), [])

    def test_main_fails_on_a_repeated_pair_and_passes_clean(self):
        stream = io.StringIO()
        with redirect_stdout(stream):
            status = duplicate_tests.main([], scan=lambda: ["shared/a.py|shared/b.py: 1 block(s)"])
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] Test duplicates", stream.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(duplicate_tests.main([], scan=lambda: []), 0)


if __name__ == "__main__":
    unittest.main()
