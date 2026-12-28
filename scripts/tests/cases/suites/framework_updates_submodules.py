"""Git submodule warning filtering for framework updates."""

import unittest

from scripts.download.frameworks import update_shared as updater


class SubmoduleNoiseTests(unittest.TestCase):
    def test_duplicate_gitmodules_warnings_are_dropped_and_real_errors_are_kept(self):
        text = (
            "warning: abc:.gitmodules, multiple configurations found for 'submodule.x.path'. Skipping second one!\n"
            "fatal: unable to access the repository"
        )
        cleaned = updater.without_submodule_noise(text)
        self.assertNotIn("multiple configurations", cleaned)
        self.assertIn("fatal: unable to access", cleaned)
