"""The one-way audit flags renamed structural copies and parallel same-verb writers."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.audit import one_way_audit


class OneWayAuditTests(unittest.TestCase):
    def _findings(self, body: str) -> list[str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "module.py"
            path.write_text(body, encoding="utf-8")
            return one_way_audit._scan([path])

    def test_a_renamed_structural_copy_fails(self):
        body = (
            "def first(rows):\n"
            "    total = 0\n"
            "    for row in rows:\n"
            "        total += row\n"
            "    return total\n"
            "\n"
            "def second(items):\n"
            "    count = 0\n"
            "    for item in items:\n"
            "        count += item\n"
            "    return count\n"
        )
        findings = self._findings(body)
        self.assertEqual(len(findings), 1)
        self.assertIn("share one AST shape", findings[0])
        self.assertIn("first", findings[0])
        self.assertIn("second", findings[0])

    def test_a_delegating_wrapper_is_not_a_second_implementation(self):
        body = "def first(rows):\n    return load(rows)\n\ndef second(items):\n    return load(items)\n"
        self.assertEqual(self._findings(body), [])

    def test_two_same_verb_writers_for_one_private_store_fail(self):
        body = (
            "def _write_records(path, data):\n"
            "    path.write_text(str(data), encoding='utf-8')\n"
            "\n"
            "def record_load(path, value):\n"
            "    data = {'value': value}\n"
            "    _write_records(path, data)\n"
            "\n"
            "def record_peak(path, value, stage):\n"
            "    data = {'value': value, 'stage': stage}\n"
            "    if stage:\n"
            "        _write_records(path, data)\n"
        )
        findings = self._findings(body)
        self.assertTrue(any("keep one writer" in finding for finding in findings), findings)
        self.assertTrue(any("record_* entry points" in finding for finding in findings), findings)

    def test_different_verbs_can_share_one_private_writer(self):
        body = (
            "def _write_records(path, data):\n"
            "    path.write_text(str(data), encoding='utf-8')\n"
            "\n"
            "def remove_entry(path, value):\n"
            "    data = {'value': value}\n"
            "    _write_records(path, data)\n"
            "\n"
            "def upsert_entry(path, value, stage):\n"
            "    data = {'value': value, 'stage': stage}\n"
            "    if stage:\n"
            "        _write_records(path, data)\n"
        )
        self.assertEqual(self._findings(body), [])


if __name__ == "__main__":
    unittest.main()
