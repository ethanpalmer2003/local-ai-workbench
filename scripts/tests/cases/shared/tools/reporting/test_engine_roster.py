"""The engine roster is a render of one data file, so it cannot drift from the facts it shows."""

import unittest

from scripts.config.shared import inference_engines as engines
from scripts.tools.reporting import engine_roster as roster


class EngineRosterTests(unittest.TestCase):
    def test_every_engine_appears_once_and_statuses_follow_the_reading_order(self):
        records = engines.engines()
        ordered = roster.rows(records)
        self.assertEqual(len(ordered), len(records))
        self.assertEqual({entry.engine for entry in ordered}, {entry.engine for entry in records})
        ranks = [roster.ORDER.index(entry.status) for entry in ordered]
        self.assertEqual(ranks, sorted(ranks))

    def test_a_parked_engine_renders_the_cause_and_revisit_it_declares(self):
        avalon = engines.named("Avalon")
        self.assertIsNotNone(avalon)
        assert avalon is not None
        text = roster.render([avalon])
        self.assertIn("| Avalon | parked |", text)
        self.assertIn("it earns another look", text)

    def test_a_dated_row_renders_the_date_its_claim_was_read(self):
        hipfire = engines.named("hipfire")
        self.assertIsNotNone(hipfire)
        assert hipfire is not None
        self.assertIn("| hipfire | blocked | 2026-12-08, v0.4.8 |", roster.render([hipfire]))

    def test_the_page_names_its_owner_and_the_command_that_writes_it(self):
        text = roster.render(engines.engines())
        self.assertIn("scripts.tools.reporting.engine_roster", text)
        self.assertIn("inference_engines.yaml", text)

    def test_the_committed_page_is_the_render_of_the_current_file(self):
        self.assertEqual(roster.OUTPUT.read_text(encoding="utf-8"), roster.render(engines.engines()))


if __name__ == "__main__":
    unittest.main()
