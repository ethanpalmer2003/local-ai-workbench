"""The shared walk holds the listing and file text for one run, and nothing outside it."""

import unittest
from pathlib import Path

from scripts.shared import file_sets


class SharedWalkTests(unittest.TestCase):
    def test_the_listing_is_walked_once_inside_a_run(self):
        calls: list[str] = []

        def walk() -> list[str]:
            calls.append("walk")
            return ["a.py"]

        with file_sets.cached():
            first = file_sets.tracked_files(walk)
            second = file_sets.tracked_files(walk)
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)

    def test_the_maintained_set_is_walked_once_inside_a_run(self):
        with file_sets.cached():
            first = file_sets.maintained_files()
            second = file_sets.maintained_files()
        self.assertEqual(first, second)

    def test_text_is_read_once_per_encoding_and_error_mode(self):
        with file_sets.cached():
            first = file_sets.read_text(Path(__file__), encoding="utf-8", errors="replace")
            second = file_sets.read_text(Path(__file__), encoding="utf-8", errors="replace")
        self.assertEqual(first, second)
        self.assertIn("SharedWalkTests", first)

    def test_a_different_encoding_does_not_reuse_the_entry(self):
        bom = Path(__file__).with_name("__bom_probe__.md")
        bom.write_bytes(b"\xef\xbb\xbf# Heading\n")
        self.addCleanup(bom.unlink)
        with file_sets.cached():
            plain = file_sets.read_text(bom, encoding="utf-8", errors="replace")
            stripped = file_sets.read_text(bom, encoding="utf-8-sig", errors="replace")
        self.assertTrue(plain.startswith("\ufeff"))
        self.assertFalse(stripped.startswith("\ufeff"))

    def test_nothing_is_held_after_the_run_ends(self):
        calls: list[str] = []

        def walk() -> list[str]:
            calls.append("walk")
            return ["a.py"]

        with file_sets.cached():
            file_sets.tracked_files(walk)
        file_sets.tracked_files(walk)
        self.assertEqual(len(calls), 2)

    def test_a_writer_outside_the_run_sees_its_own_change(self):
        target = Path(__file__).with_name("__fresh_probe__.txt")
        self.addCleanup(target.unlink)
        target.write_text("before", encoding="utf-8")
        with file_sets.cached():
            self.assertEqual(file_sets.read_text(target), "before")
        target.write_text("after", encoding="utf-8")
        self.assertEqual(file_sets.read_text(target), "after")


if __name__ == "__main__":
    unittest.main()
