"""The exception inventory counts and reports every registered exception family."""

import contextlib
import io
import unittest

from scripts.config import project_config as project_cfg
from scripts.review.registries import exceptions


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


if __name__ == "__main__":
    unittest.main()
