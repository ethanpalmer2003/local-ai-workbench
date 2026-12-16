"""The direct-write report names non-temporary writes and ignores temporary-file staging."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.tools import atomic_writes


class AtomicWriteAuditTests(unittest.TestCase):
    def test_a_direct_write_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.py"
            path.write_text('state.write_text("{}", encoding="utf-8")\n', encoding="utf-8")
            found = atomic_writes._direct_writes(path)
        self.assertEqual(len(found), 1)
        self.assertIn("state.write_text", found[0])

    def test_a_temporary_file_write_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.py"
            path.write_text('temporary.write_text("{}", encoding="utf-8")\n', encoding="utf-8")
            self.assertEqual(atomic_writes._direct_writes(path), [])

    def test_write_bytes_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "blob.py"
            path.write_text('target.write_bytes(b"x")\n', encoding="utf-8")
            found = atomic_writes._direct_writes(path)
        self.assertEqual(len(found), 1)
        self.assertIn("target.write_bytes", found[0])


if __name__ == "__main__":
    unittest.main()
