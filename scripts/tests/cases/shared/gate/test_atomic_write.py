"""Atomic writes replace the target after the temporary file closes. Failures leave it intact."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.shared.io import atomic


class AtomicWriteTests(unittest.TestCase):
    def test_write_text_replaces_existing_content(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "state.json"
            target.write_text("old", encoding="utf-8")
            atomic.write_text(target, '{"new": true}\n')
            self.assertEqual(target.read_text(encoding="utf-8"), '{"new": true}\n')
            self.assertEqual(list(Path(folder).glob(".state.json.*.tmp")), [])

    def test_write_bytes_creates_the_parent_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "nested" / "blob.bin"
            atomic.write_bytes(target, b"payload")
            self.assertEqual(target.read_bytes(), b"payload")

    def test_a_transient_permission_error_retries_replace(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "state.json"
            target.write_text("old", encoding="utf-8")
            replace = atomic.os.replace
            calls = []

            def flaky(source: Path, destination: Path) -> None:
                calls.append(source)
                if len(calls) == 1:
                    raise PermissionError("sharing violation")
                replace(source, destination)

            with patch.object(atomic.os, "replace", side_effect=flaky), patch.object(atomic.time, "sleep") as sleep:
                atomic.write_text(target, "new")
            self.assertEqual(target.read_text(encoding="utf-8"), "new")
            self.assertEqual(len(calls), 2)
            sleep.assert_called_once_with(atomic.REPLACE_BACKOFF_S)

    def test_a_persistent_permission_error_keeps_the_old_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "state.json"
            target.write_text("old", encoding="utf-8")
            with (
                patch.object(atomic.os, "replace", side_effect=PermissionError("locked")),
                patch.object(atomic.time, "sleep") as sleep,
                self.assertRaisesRegex(PermissionError, "locked"),
            ):
                atomic.write_text(target, "new")
            self.assertEqual(target.read_text(encoding="utf-8"), "old")
            self.assertEqual(list(Path(folder).glob(".state.json.*.tmp")), [])
            self.assertEqual(sleep.call_count, atomic.REPLACE_ATTEMPTS - 1)

    def test_a_failed_replace_preserves_the_old_file_and_removes_the_temporary(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "state.json"
            target.write_text("old", encoding="utf-8")
            with (
                patch.object(atomic.os, "replace", side_effect=OSError("replace failed")),
                self.assertRaisesRegex(OSError, "replace failed"),
            ):
                atomic.write_text(target, "new")
            self.assertEqual(target.read_text(encoding="utf-8"), "old")
            self.assertEqual(list(Path(folder).glob(".state.json.*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
