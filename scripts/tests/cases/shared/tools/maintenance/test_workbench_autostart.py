"""The workbench autostart waits for shared data before the unit starts the dashboard."""

import tempfile
import unittest
from pathlib import Path

from scripts.tools.maintenance import workbench_autostart


class AutostartWaitTests(unittest.TestCase):
    def test_wait_for_data_returns_at_once_when_the_folder_exists(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(workbench_autostart.wait_for_data(Path(folder), 0))

    def test_wait_for_data_fails_after_its_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "absent"
            self.assertFalse(workbench_autostart.wait_for_data(missing, 0))


if __name__ == "__main__":
    unittest.main()
