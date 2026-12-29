"""The exception inventory counts and reports every registered exception family."""

import contextlib
import dataclasses
import io
import unittest
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.registries import exceptions
from scripts.tests.shared.paths import CasePaths


class ExceptionInventoryTests(unittest.TestCase):
    def test_every_family_has_an_existing_owner_and_non_negative_count(self):
        rows = exceptions._families()
        self.assertTrue(rows)
        self.assertEqual({row.kind for row in rows}, {"baseline", "exemption", "allowlist", "derived"})
        self.assertEqual(len({row.name for row in rows}), len(rows))
        for row in rows:
            with self.subTest(family=row.name):
                self.assertTrue((project_cfg.BASE_DIR / row.owner).is_file(), row.owner)
                self.assertGreaterEqual(row.count, 0)

    def test_the_report_prints_family_rows_and_kind_totals(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(exceptions.main([]), 0)
        text = output.getvalue()
        self.assertIn("Test-coupling baseline", text)
        self.assertIn("General-specific code exemptions", text)
        self.assertIn("baseline=", text)
        self.assertIn("exemption=", text)
        self.assertIn("allowlist=", text)
        self.assertIn("derived=", text)

    def test_totals_are_the_sum_of_each_kind(self):
        rows = exceptions._families()
        totals = exceptions._totals(rows)
        self.assertEqual(totals, {kind: sum(row.count for row in rows if row.kind == kind) for kind in totals})

    def test_every_family_documents_a_reason(self):
        for row in exceptions._families():
            with self.subTest(family=row.name):
                self.assertTrue(row.detail.strip())

    def test_the_approved_snapshot_matches_the_live_families(self):
        self.assertEqual(exceptions._approval_findings(), [])
        self.assertEqual(exceptions.check_main([]), 0)

    def test_a_new_or_expanded_exception_needs_user_approval(self):
        rows = exceptions._families()
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "approved-exceptions.json"
            exceptions._write_approved(rows, path=path)
            grown = [dataclasses.replace(rows[0], count=rows[0].count + 1), *rows[1:]]
            findings = exceptions._approval_findings(grown, path)
            self.assertTrue(any("explicit user approval" in finding for finding in findings))
            added = [*rows, dataclasses.replace(rows[0], name="New exception")]
            findings = exceptions._approval_findings(added, path)
            self.assertTrue(any("new exception family" in finding for finding in findings))


if __name__ == "__main__":
    unittest.main()
