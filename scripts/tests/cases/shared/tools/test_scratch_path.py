"""A scratch path names its own removal, so an assertion after the block reads as the mistake it is."""

import unittest

from scripts.tests.shared import paths


class ScratchPathTests(unittest.TestCase):
    def test_a_live_path_behaves_as_a_plain_path(self):
        with paths.removed_on_exit(paths.project_cfg.STATE_DIR / "temp" / "scratch-path-probe") as folder:
            target = folder / "note.txt"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("fresh", encoding="utf-8")
            self.assertTrue(target.is_file())
            self.assertEqual(target.read_text(encoding="utf-8"), "fresh")

    def test_reading_after_the_block_names_the_mistake(self):
        with paths.removed_on_exit(paths.project_cfg.STATE_DIR / "temp" / "scratch-path-probe") as folder:
            target = folder / "note.txt"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("fresh", encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, paths.GONE_REASON):
            target.read_text(encoding="utf-8")

    def test_testing_a_removed_path_for_file_also_names_it(self):
        with paths.removed_on_exit(paths.project_cfg.STATE_DIR / "temp" / "scratch-path-probe") as folder:
            pass
        for probe in (folder.read_bytes, folder.is_file, folder.is_dir, folder.stat, folder.iterdir):
            with self.subTest(probe=probe.__name__), self.assertRaisesRegex(AssertionError, paths.GONE_REASON):
                probe()

    def test_a_write_after_the_block_is_left_to_the_operating_system(self):
        # - a write is how a test creates the file it reads, so it is not the misplaced-assertion mistake
        with paths.removed_on_exit(paths.project_cfg.STATE_DIR / "temp" / "scratch-path-probe") as folder:
            target = folder / "note.txt"
        with self.assertRaises(FileNotFoundError):
            target.write_text("late", encoding="utf-8")
