"""Workbench data volume mount status and action."""

import tempfile
import unittest
from pathlib import Path

from src.launchers.workbench import data_mount


class DataMountTests(unittest.TestCase):
    def test_status_row_tracks_data_folder_presence(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "data"
            self.assertFalse(data_mount.status_row(target)["mounted"])
            target.mkdir()
            row = data_mount.status_row(target)
        self.assertTrue(row["mounted"])
        self.assertEqual(row["path"], target.resolve().as_posix())

    def test_mount_returns_current_status_when_already_mounted(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "data"
            target.mkdir()
            self.assertTrue(data_mount.mount(target)["mounted"])

    def test_mount_fails_without_a_mountable_volume(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "data"
            with self.assertRaisesRegex(RuntimeError, "Could not mount"):
                data_mount.mount(target)


if __name__ == "__main__":
    unittest.main()
