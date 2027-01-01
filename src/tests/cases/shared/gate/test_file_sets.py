"""The file sets nest: every text file and every maintained file is a tracked file."""

import tempfile
import unittest
from pathlib import Path

from src.shared import file_sets


def _write(root: Path, name: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("content\n", encoding="utf-8")


class NestingTests(unittest.TestCase):
    def test_every_tracked_text_file_is_in_the_tracked_set(self):
        """c.exe is binary and gone.md is deleted, so only the two text files survive."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("a.md", "src/b.py", "bin/c.exe"):
                _write(root, name)
            listed = ["a.md", "src/b.py", "bin/c.exe", "gone.md"]
            self.assertEqual(set(file_sets.tracked_text_files(root, lister=lambda _root: listed)), {"a.md", "src/b.py"})
            self.assertLessEqual(set(file_sets.tracked_text_files(root, lister=lambda _root: listed)), set(listed))

    def test_every_maintained_file_is_in_the_tracked_set(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            src_dir, batch_dirs = base / "src", (base / "bin", base / "scripts")
            for name in ("top.md", "src/a.py", "bin/b.bat", "scripts/c.bat", "docs/d.md", ".agents/e.md"):
                _write(base, name)
            _write(base, "src/parked/e.py")
            _write(base, "src/f.txt")
            maintained = {
                path.relative_to(base).as_posix()
                for path in file_sets.maintained_files(base, src_dir=src_dir, batch_dirs=batch_dirs)
            }
            self.assertEqual(
                maintained, {"top.md", "src/a.py", "bin/b.bat", "scripts/c.bat", "docs/d.md", ".agents/e.md"}
            )
            tracked = {
                path.relative_to(base).as_posix()
                for path in file_sets.tracked_files(lister=lambda: sorted(maintained), base_dir=base)
            }
            self.assertLessEqual(maintained, tracked)


if __name__ == "__main__":
    unittest.main()
