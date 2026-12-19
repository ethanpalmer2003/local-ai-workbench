"""The generated ASR inventory covers every startup engine and file profile."""

import unittest

from scripts.benchmarks.speech.asr.coverage import coverage
from scripts.config import launcher_profiles as profile_cfg
from scripts.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from scripts.tools.reporting import asr_engines


def _section(text: str, title: str) -> str:
    return text.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]


class AsrEnginesTests(unittest.TestCase):
    def test_every_startup_choice_and_file_profile_appears_once_in_its_section(self):
        text = asr_engines._render()
        startup = _section(text, "Startup choices")
        for engine in profile_cfg.AsrStartupEngine:
            self.assertEqual(startup.count(f"| `{engine.value}` |"), 1, engine.value)
        files = _section(text, "File profiles")
        for key in ASR_FILE_PROFILES:
            self.assertEqual(files.count(f"| `{key}` |"), 1, key)
        ledger = _section(text, "Coverage and capabilities")
        for row in coverage():
            self.assertEqual(ledger.count(f"| `{row['engine']}` |"), 1, row["engine"])

    def test_the_page_matches_its_source(self):
        self.assertEqual(asr_engines.OUTPUT.read_text(encoding="utf-8"), asr_engines._render())


if __name__ == "__main__":
    unittest.main()
