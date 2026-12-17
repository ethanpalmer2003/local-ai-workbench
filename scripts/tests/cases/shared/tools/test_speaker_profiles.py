"""Private speaker profiles join clone voices to visual descriptions and installed LoRAs."""

import unittest
from pathlib import Path

from scripts.config import speaker_profiles
from scripts.tests.shared.paths import CasePaths


class SpeakerProfileTests(unittest.TestCase):
    def test_speakers_join_each_clone_voice_to_an_optional_description_and_installed_loras(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            overlay, loras = root / "overlay", root / "loras"
            overlay.mkdir()
            loras.mkdir()
            (loras / "alpha-style.safetensors").write_bytes(b"lora")
            (loras / "beta-style.safetensors").write_bytes(b"lora")
            (overlay / "voice_sources.yaml").write_text(
                "voices:\n  alpha: {}\n  beta: {}\n  gamma: {}\n", encoding="utf-8"
            )
            (overlay / "speakers.yaml").write_text(
                "speakers:\n"
                "  alpha:\n"
                "    label: Alpha\n"
                "    description: A calm test speaker in a blue coat.\n"
                "    loras:\n"
                "      - file: alpha-style.safetensors\n"
                "        weight: 0.6\n"
                "      - file: missing.safetensors\n"
                "        weight: 1\n"
                "      - file: ../alpha-style.safetensors\n"
                "        weight: 1\n"
                "  beta:\n"
                "    loras:\n"
                "      - file: beta-style.safetensors\n"
                "        weight: true\n",
                encoding="utf-8",
            )
            self.assertEqual(
                speaker_profiles._installed_loras(loras), ["alpha-style.safetensors", "beta-style.safetensors"]
            )
            rows = speaker_profiles.profiles(overlay=overlay, loras=loras)
        self.assertEqual([row["id"] for row in rows], ["alpha", "beta", "gamma"])
        self.assertEqual(rows[0]["label"], "Alpha")
        self.assertEqual(rows[0]["voice"], "alpha")
        self.assertEqual(rows[0]["description"], "A calm test speaker in a blue coat.")
        self.assertEqual(rows[0]["loras"], [{"file": "alpha-style.safetensors", "weight": 0.6}])
        self.assertEqual(rows[1]["voice"], "beta")
        self.assertEqual(rows[1]["loras"], [])
        self.assertEqual(rows[2], {"id": "gamma", "label": "gamma", "voice": "gamma", "description": "", "loras": []})

    def test_the_default_speaker_comes_from_the_overlay_choice(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            overlay = root / "overlay"
            overlay.mkdir()
            loras = root / "loras"
            loras.mkdir()
            (overlay / "voice_sources.yaml").write_text("voices:\n  alpha: {}\n  beta: {}\n", encoding="utf-8")
            (overlay / "speakers.yaml").write_text(
                "default: beta\nspeakers:\n  alpha: {}\n  beta: {}\n", encoding="utf-8"
            )
            self.assertEqual(speaker_profiles.default_speaker(overlay=overlay, loras=loras), "beta")
            (overlay / "speakers.yaml").write_text("speakers:\n  alpha: {}\n  beta: {}\n", encoding="utf-8")
            self.assertEqual(speaker_profiles.default_speaker(overlay=overlay, loras=loras), "alpha")

    def test_every_clone_voice_appears_without_a_speaker_file(self):
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            overlay = root / "overlay"
            overlay.mkdir()
            loras = root / "loras"
            loras.mkdir()
            (overlay / "voice_sources.yaml").write_text("voices:\n  alpha: {}\n  beta: {}\n", encoding="utf-8")
            rows = speaker_profiles.profiles(overlay=overlay, loras=loras)
        self.assertEqual([row["id"] for row in rows], ["alpha", "beta"])
        self.assertTrue(all(row["description"] == "" and row["loras"] == [] for row in rows))


if __name__ == "__main__":
    unittest.main()
