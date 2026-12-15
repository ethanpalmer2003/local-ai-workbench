"""Option sprawl: one reader per setting and one default per value."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.audit import option_sprawl


class OptionSprawlTests(unittest.TestCase):
    def test_one_env_reader_is_clean(self):
        text = 'import os\nvalue = os.environ.get("AI_ONE")\n'
        sites = option_sprawl._option_reads("a.py", text)
        self.assertEqual([(site.kind, site.key, site.line) for site in sites], [("env", "AI_ONE", 2)])

    def test_system_environment_is_not_an_option(self):
        text = 'import os\npath = os.environ.get("PATH")\nlocal = os.getenv("LOCALAPPDATA")\n'
        self.assertEqual(option_sprawl._option_reads("a.py", text), [])

    def test_a_duplicate_env_reader_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = root / "a.py"
            second = root / "b.py"
            first.write_text('import os\nvalue = os.environ.get("AI_ONE")\n', encoding="utf-8")
            second.write_text('import os\nvalue = os.getenv("AI_ONE")\n', encoding="utf-8")
            found = option_sprawl._duplicate_reads([first, second])
        self.assertEqual(len(found), 1)
        self.assertIn("env option 'AI_ONE' is read in 2 places", found[0])
        self.assertIn("keep one reader", found[0])

    def test_a_duplicate_overlay_reader_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.py"
            path.write_text(
                'import local_overlay\nfirst = local_overlay.setting("video.prompt", "")\n'
                'second = local_overlay.setting("video.prompt", "")\n',
                encoding="utf-8",
            )
            found = option_sprawl._duplicate_reads([path])
        self.assertEqual(len(found), 1)
        self.assertIn("overlay option 'video.prompt' is read in 2 places", found[0])

    def test_a_default_alias_is_reported_as_one_more_default(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.py"
            path.write_text('DEFAULT_ONE = "value"\nDEFAULT_TWO = DEFAULT_ONE\n', encoding="utf-8")
            found = option_sprawl._duplicate_defaults([path])
        self.assertEqual(len(found), 1)
        self.assertIn("defaults resolve to 'value'", found[0])
        self.assertIn("DEFAULT_ONE", found[0])
        self.assertIn("DEFAULT_TWO", found[0])

    def test_distinct_defaults_are_clean(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.py"
            path.write_text('DEFAULT_ONE = "one"\nDEFAULT_TWO = "two"\n', encoding="utf-8")
            self.assertEqual(option_sprawl._duplicate_defaults([path]), [])


if __name__ == "__main__":
    unittest.main()
