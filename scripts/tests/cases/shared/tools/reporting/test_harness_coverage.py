"""The harness coverage page matches the adapter imports and the active target."""

import unittest

from scripts.tools.reporting import harness_coverage


class HarnessCoverageTests(unittest.TestCase):
    def test_the_page_matches_the_adapters(self):
        self.assertEqual(harness_coverage._render(), harness_coverage.PAGE.read_text(encoding="utf-8"))

    def test_the_active_harness_is_openchamber(self):
        self.assertEqual(harness_coverage.ACTIVE, "OpenChamber")
