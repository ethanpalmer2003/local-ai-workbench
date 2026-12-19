"""Reference-clip quality checks for the clone voices."""

import unittest

from scripts.review import voice_references


class VoiceReferences(unittest.TestCase):
    def test_sound_annotations_scene_text_and_broken_characters_are_flagged(self):
        self.assertEqual(voice_references._problems("in three two one... cough cough"), ["sound annotation: cough"])
        self.assertEqual(voice_references._problems("(whispering) hello"), ["scene direction brackets"])
        self.assertEqual(voice_references._problems("Iâ€™m here"), ["broken characters"])
        self.assertEqual(voice_references._problems("Hello there."), [])

    def test_a_voice_without_a_reference_is_reported(self):
        rows = voice_references._report(["2b"], lambda _voice: None)
        self.assertEqual(rows, [{"voice": "2b", "clip": "", "problems": ["no reference clip"]}])

    def test_a_conforming_reference_reports_no_problems(self):
        rows = voice_references._report(["2b"], lambda _voice: ("clip.wav", "Operator, come in."))
        self.assertEqual(rows, [{"voice": "2b", "clip": "clip.wav", "problems": []}])
