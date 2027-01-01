"""The central deactivated registry overrides catalog rows without deleting reinstall recipes."""

import unittest

from src.config.shared import deactivated
from src.download.frameworks import framework_catalog


class DeactivatedTests(unittest.TestCase):
    def test_llm_engine_state_is_not_duplicated_in_deactivated_records(self):
        records = deactivated.records()
        self.assertFalse(
            any(name.startswith(("loom/", "hrx/")) or name in {"rustingstrata", "avalon"} for name in records)
        )

    def test_apply_deactivated_marks_rows_inactive_and_rejects_unknown_tools(self):
        tool = framework_catalog.ToolSpec("demo", "", framework_catalog.ReleaseType.SOURCE)
        rows = framework_catalog._apply_deactivated([tool], {"demo": "slow"})
        self.assertFalse(rows[0].in_use)
        self.assertEqual(rows[0].deferred_reason, "slow")
        with self.assertRaises(ValueError):
            framework_catalog._apply_deactivated([tool], {"missing": "slow"})
        loom = framework_catalog.ToolSpec("loom/sdk", "", framework_catalog.ReleaseType.SDK)
        with self.assertRaisesRegex(ValueError, "inference_engines.yaml"):
            framework_catalog._apply_deactivated([loom], {"loom/sdk": "paused"})


if __name__ == "__main__":
    unittest.main()
