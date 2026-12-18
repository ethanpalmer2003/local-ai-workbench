"""Local state warnings name expired trash without deleting it."""

import unittest
from datetime import date, timedelta
from pathlib import Path

from scripts.tools.maintenance.local_state import _trash_warnings


class LocalStateTrashTests(unittest.TestCase):
    def test_expired_trash_is_a_warning(self):
        from scripts.tests.shared.paths import CasePaths

        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder) / "trash"
            expired = root / (date.today() - timedelta(days=3)).isoformat()
            expired.mkdir(parents=True)
            (expired / "held.txt").write_text("held", encoding="utf-8")
            warnings = _trash_warnings(root)
        self.assertEqual(len(warnings), 1)
        self.assertIn("Expired trash folder", warnings[0])
        self.assertIn("past the 2 day expiry", warnings[0])


if __name__ == "__main__":
    unittest.main()
