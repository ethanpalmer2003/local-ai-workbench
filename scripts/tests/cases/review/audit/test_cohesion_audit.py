"""The cohesion audit fails split subjects and duplicate vocabularies, and passes one object."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.audit import cohesion_audit


class CohesionAuditTests(unittest.TestCase):
    def _findings(self, body: str) -> list[str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "module.py"
            path.write_text(body, encoding="utf-8")
            return cohesion_audit._findings([path])

    def test_parallel_subject_tables_fail(self):
        body = 'A = {"a": "1", "b": "2", "c": "3", "d": "4"}\nB = {"a": "x", "b": "y", "c": "z", "d": "w"}\n'
        self.assertEqual(len(self._findings(body)), 1)

    def test_one_record_per_subject_passes(self):
        body = 'ROWS = (("a", "1", "x"), ("b", "2", "y"), ("c", "3", "z"), ("d", "4", "w"))\n'
        self.assertEqual(self._findings(body), [])

    def test_a_duplicate_vocabulary_fails(self):
        body = (
            "from enum import Enum\n"
            "class First(str, Enum):\n"
            '    ONE = "one"\n'
            '    TWO = "two"\n'
            "class Second(str, Enum):\n"
            '    ONE = "one"\n'
            '    TWO = "two"\n'
        )
        findings = self._findings(body)
        self.assertTrue(any("duplicate vocabulary" in finding for finding in findings), findings)

    def test_a_declared_exemption_with_a_reason_passes(self):
        body = (
            'COHESION_EXEMPT = "the format stores two maps"\n'
            'A = {"a": "1", "b": "2", "c": "3", "d": "4"}\n'
            'B = {"a": "x", "b": "y", "c": "z", "d": "w"}\n'
        )
        self.assertEqual(self._findings(body), [])

    def test_an_exemption_without_a_reason_does_not_pass(self):
        body = (
            'COHESION_EXEMPT = ""\n'
            'A = {"a": "1", "b": "2", "c": "3", "d": "4"}\n'
            'B = {"a": "x", "b": "y", "c": "z", "d": "w"}\n'
        )
        self.assertEqual(len(self._findings(body)), 1)


if __name__ == "__main__":
    unittest.main()
