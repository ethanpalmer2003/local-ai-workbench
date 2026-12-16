"""Private speaker profiles join clone voices to visual descriptions and installed LoRAs."""

import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.config import launcher_base as base_cfg
from scripts.config import local_overlay, speaker_profiles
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
            with (
                patch.object(local_overlay, "overlay_dir", return_value=overlay),
                patch.object(base_cfg, "SDCPP_LORA_DIR", loras),
            ):
                self.assertEqual(
                    speaker_profiles.installed_loras(), ["alpha-style.safetensors", "beta-style.safetensors"]
                )
                rows = speaker_profiles.profiles()
        self.assertEqual([row["id"] for row in rows], ["alpha", "beta", "gamma"])
        self.assertEqual(rows[0]["label"], "Alpha")
        self.assertEqual(rows[0]["voice"], "alpha")
        self.assertEqual(rows[0]["description"], "A calm test speaker in a blue coat.")
        self.assertEqual(rows[0]["loras"], [{"file": "alpha-style.safetensors", "weight": 0.6}])
        self.assertEqual(rows[1]["voice"], "beta")
        self.assertEqual(rows[1]["loras"], [])
        self.assertEqual(rows[2], {"id": "gamma", "label": "gamma", "voice": "gamma", "description": "", "loras": []})

    def test_the_default_speaker_comes_from_the_overlay_choice(self):
        with (
            patch.object(local_overlay, "voice_ids", return_value=("alpha", "beta")),
            patch.object(local_overlay, "speakers", return_value={"alpha": {}, "beta": {}}),
            patch.object(local_overlay, "default_speaker", return_value="beta"),
            patch.object(speaker_profiles, "installed_loras", return_value=[]),
        ):
            self.assertEqual(speaker_profiles.default_speaker(), "beta")
        with (
            patch.object(local_overlay, "voice_ids", return_value=("alpha", "beta")),
            patch.object(local_overlay, "speakers", return_value={"alpha": {}, "beta": {}}),
            patch.object(local_overlay, "default_speaker", return_value=""),
            patch.object(speaker_profiles, "installed_loras", return_value=[]),
        ):
            self.assertEqual(speaker_profiles.default_speaker(), "alpha")

    def test_every_clone_voice_appears_without_a_speaker_file(self):
        with (
            patch.object(local_overlay, "voice_ids", return_value=("alpha", "beta")),
            patch.object(local_overlay, "speakers", return_value={}),
            patch.object(speaker_profiles, "installed_loras", return_value=[]),
        ):
            rows = speaker_profiles.profiles()
        self.assertEqual([row["id"] for row in rows], ["alpha", "beta"])
        self.assertTrue(all(row["description"] == "" and row["loras"] == [] for row in rows))


if __name__ == "__main__":
    unittest.main()
