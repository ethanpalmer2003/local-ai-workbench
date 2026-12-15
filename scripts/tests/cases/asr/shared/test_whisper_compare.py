"""Accuracy metric contracts used by the saved-audio Whisper comparison."""

import unittest

from scripts.benchmarks.asr.metrics import word_errors
from scripts.benchmarks.asr.whisper_embedded_compare import _command, _summary_cell


class WhisperCompareTests(unittest.TestCase):
    def test_only_explicit_flash_variant_enables_flash(self):
        self.assertNotIn("-ng", _command("latest-vulkan"))
        self.assertIn("-nfa", _command("latest-vulkan"))
        self.assertIn("-fa", _command("vulkan-fa"))
        self.assertNotIn("-nfa", _command("vulkan-fa"))

    def test_an_engine_with_no_sample_for_a_clip_reads_unavailable(self):
        """one failed engine must not abort the table or be formatted as zero."""
        self.assertEqual(_summary_cell({"median_seconds": None, "wer": None}), "unavailable")
        self.assertEqual(_summary_cell({"median_seconds": 1.25, "wer": None}), "unavailable")
        self.assertEqual(_summary_cell({"median_seconds": 1.25, "wer": 0.5}), "1.250 / 50.0%")

    def test_formatting_and_equivalent_spelling_are_not_recognition_errors(self):
        result = word_errors("Let's practice at a caf\u00e9.", "LET'S practice at a cafe!")
        self.assertEqual(result, {"word_errors": 0, "reference_words": 5, "wer": 0.0})

    def test_insertions_deletions_and_substitutions_are_counted(self):
        self.assertEqual(word_errors("one two three", "one four three five")["word_errors"], 2)
        self.assertEqual(word_errors("one two three", "one three")["word_errors"], 1)
        self.assertAlmostEqual(word_errors("one two three", "one four three five")["wer"], 2 / 3)

    def test_missing_reference_does_not_claim_zero_error(self):
        self.assertIsNone(word_errors("", "one")["wer"])


if __name__ == "__main__":
    unittest.main()
