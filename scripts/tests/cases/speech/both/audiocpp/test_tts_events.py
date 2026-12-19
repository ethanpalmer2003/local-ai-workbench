"""The Breeze 2 vocal-event table: the vendor's file, the adapter's source, and the filter's behavior."""

import json
import unittest
from pathlib import Path

from scripts.config.speech.both.audiocpp import tts_events
from scripts.launchers.speech.both.audiocpp import tts_text_processing

EXPECTED_EVENTS = 34


class BreezeEventTableTests(unittest.TestCase):
    def test_the_documented_english_set_is_complete(self):
        events = tts_events._events()
        self.assertEqual(len(events), EXPECTED_EVENTS)
        self.assertTrue(all(event.category for event in events))

    def test_every_spelling_is_parenthesized_and_belongs_to_one_event(self):
        seen: dict[str, str] = {}
        for event in tts_events._events():
            self.assertTrue(event.tags, event.canonical)
            for tag in event.tags:
                self.assertTrue(tag.startswith("(") and tag.endswith(")"), tag)
                self.assertNotIn(tag, seen, f"{tag} belongs to {seen.get(tag)} and {event.canonical}")
                seen[tag] = event.canonical

    def test_the_file_names_its_source(self):
        payload = json.loads(tts_events.EVENTS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(payload["source"], "https://docs.breezeblue.ai/guides/audio-tags")
        self.assertRegex(payload["retrieved"], r"^\d{4}-\d{2}-\d{2}$")

    def test_the_vendors_spellings_are_accepted(self):
        """the model card's plain forms work too, and the adapter keeps them."""
        accepted = tts_events.tags()
        for tag in ("(laughs)", "(clears throat)", "(breathing heavily)", "(smacks lips)", "(pause)"):
            self.assertIn(tag, accepted)
        for tag in ("(laugh)", "(sigh)", "(cough)"):
            self.assertIn(tag, accepted)


class BreezeVocalAdapterTests(unittest.TestCase):
    def test_the_adapter_reads_the_file_rather_than_its_own_list(self):
        self.assertEqual(tts_text_processing.BREEZE_VOCAL_EVENTS.allowed_vocal_events, tts_events.tags())

    def test_a_documented_event_is_sent_as_the_vendors_tag(self):
        self.assertEqual(tts_text_processing.filter_breeze_vocal_events("(laughs) hello"), "(laughs) hello")

    def test_an_alternate_spelling_resolves_to_the_vendors_tag(self):
        """singular to plural, plural to singular, and the model card's plain forms all normalize."""
        cases = {
            "(laugh)": "(laughs)",
            "(giggles)": "(giggles)",
            "(clear throat)": "(clears throat)",
            "(clears throat)": "(clears throat)",
            "(sing)": "(singing)",
            "(breathing heavily)": "(breathing heavily)",
            "(pause)": "(pause)",
        }
        for sent, expected in cases.items():
            with self.subTest(sent=sent):
                self.assertEqual(tts_text_processing.filter_breeze_vocal_events(f"{sent} hi"), f"{expected} hi")

    def test_an_undocumented_parenthetical_is_unwrapped(self):
        self.assertEqual(tts_text_processing.filter_breeze_vocal_events("(waves hello)"), "waves hello")

    def test_an_event_with_extra_words_is_trimmed_to_the_vendors_tag(self):
        self.assertEqual(tts_text_processing.filter_breeze_vocal_events("(giggles softly)"), "(giggles)")
        self.assertEqual(tts_text_processing.filter_breeze_vocal_events("(giggle softly)"), "(giggles)")

    def test_the_vendors_tag_comes_first_in_each_event(self):
        """the loader resolves alternates to tags[0], so it must be the documented spelling."""
        cases = {"laugh": "(laughs)", "clear throat": "(clears throat)", "sing": "(singing)"}
        for event in tts_events._events():
            if event.canonical in cases:
                self.assertEqual(event.tags[0], cases[event.canonical], event.canonical)

    def test_the_path_points_at_the_tracked_file(self):
        self.assertTrue(Path(tts_events.EVENTS_PATH).is_file())
