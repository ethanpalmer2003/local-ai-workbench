"""Live suite stamps: a passing target set is skipped while its sources are unchanged."""

import os
import unittest
from unittest.mock import patch

from src.config.shared.runners import live_stamp


class LiveStampTests(unittest.TestCase):
    def test_a_recorded_target_set_is_unchanged_whatever_the_order(self) -> None:
        """the order of targets is the subject. A real fingerprint would also hash installed files."""
        store: dict[str, dict[str, str]] = {}

        def stamps() -> dict[str, dict[str, str]]:
            return store

        def current() -> str:
            return "fixed"

        live_stamp._record("launchers", ["sdcpp", "kobold"], stamps=stamps, save=store.update, current=current)
        self.assertTrue(live_stamp._unchanged("launchers", ["kobold", "sdcpp"], stamps=stamps, current=current))
        self.assertFalse(live_stamp._unchanged("launchers", ["sdcpp"], stamps=stamps, current=current))
        self.assertFalse(live_stamp._unchanged("backends", ["sdcpp", "kobold"], stamps=stamps, current=current))

    def test_force_disables_the_skip(self) -> None:
        with patch.dict(os.environ, {"AI_LIVE_FORCE": "1"}):
            self.assertTrue(live_stamp.forced())
            self.assertFalse(live_stamp._unchanged("launchers", ["sdcpp"]))
