"""The central deactivated registry overrides catalog rows without deleting reinstall recipes."""

import unittest

from scripts.config.shared import deactivated
from scripts.download.frameworks import framework_catalog


class DeactivatedTests(unittest.TestCase):
    def test_records_include_retired_tools_and_reasons(self):
        records = deactivated.records()
        self.assertIn("rustingstrata", records)
        self.assertTrue(records["rustingstrata"])

    def test_apply_deactivated_marks_rows_inactive_and_rejects_unknown_tools(self):
        tool = framework_catalog.ToolSpec("demo", "", framework_catalog.ReleaseType.SOURCE)
        rows = framework_catalog._apply_deactivated([tool], {"demo": "slow"})
        self.assertFalse(rows[0].in_use)
        self.assertEqual(rows[0].deferred_reason, "slow")
        with self.assertRaises(ValueError):
            framework_catalog._apply_deactivated([tool], {"missing": "slow"})


if __name__ == "__main__":
    unittest.main()
