"""Batch pause settings decide whether an entry waits for Enter before closing its terminal."""

import unittest
from unittest.mock import patch

from scripts.shared import batch_pause


class BatchPauseTests(unittest.TestCase):
    def test_both_settings_on_waits_after_every_run(self):
        self.assertTrue(batch_pause.pause_needed(0, always=True, on_error=True))
        self.assertTrue(batch_pause.pause_needed(1, always=True, on_error=True))

    def test_the_error_setting_waits_only_after_a_failed_run(self):
        self.assertFalse(batch_pause.pause_needed(0, always=False, on_error=True))
        self.assertTrue(batch_pause.pause_needed(1, always=False, on_error=True))

    def test_both_settings_off_closes_at_once(self):
        self.assertFalse(batch_pause.pause_needed(0, always=False, on_error=False))
        self.assertFalse(batch_pause.pause_needed(2, always=False, on_error=False))

    def test_the_default_settings_keep_the_terminal_visible(self):
        with patch.object(batch_pause, "pause_settings", return_value=(True, True)):
            self.assertEqual(batch_pause.main(["--exit", "0"]), 0)
            self.assertEqual(batch_pause.main(["--exit", "1"]), 0)

    def test_overlay_settings_can_switch_the_wait_off(self):
        with patch.object(batch_pause, "pause_settings", return_value=(False, True)):
            self.assertEqual(batch_pause.main(["--exit", "0"]), 1)
            self.assertEqual(batch_pause.main(["--exit", "3"]), 0)


if __name__ == "__main__":
    unittest.main()
