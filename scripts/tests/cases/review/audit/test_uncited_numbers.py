"""A measured tuning bullet without a run citation is reported. A cited one is not."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.audit import uncited_numbers


class UncitedNumbersTests(unittest.TestCase):
    def test_a_measured_bullet_without_a_run_id_is_reported(self):
        text = "- Decode measured 45.7 tok/s at 32K.\n- A decision with no numbers.\n"
        found = uncited_numbers._uncited_bullets(text)
        self.assertEqual(len(found), 1)
        self.assertIn("45.7 tok/s", found[0])

    def test_a_cited_bullet_is_clean(self):
        text = "- Decode measured 45.7 tok/s at 32K (run 1797097205537388500).\n"
        self.assertEqual(uncited_numbers._uncited_bullets(text), [])

    def test_a_table_after_a_bullet_is_not_swallowed_into_it(self):
        text = "- A decision bullet with settings only.\n\n| Choice | 45.7 tok/s evidence |\n"
        self.assertEqual(uncited_numbers._uncited_bullets(text), [])

    def test_settings_without_measurements_are_not_reported(self):
        text = "- Coding default: 32K context, Q8 KV, one slot.\n"
        self.assertEqual(uncited_numbers._uncited_bullets(text), [])

    def test_scan_paths_reports_relative_component_guide_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "TUNING.md"
            path.write_text("- Decode measured 45.7 tok/s.\n", encoding="utf-8")
            found = uncited_numbers._scan_paths([path])
        self.assertEqual(found, [f"{path.as_posix()}: - Decode measured 45.7 tok/s."])


if __name__ == "__main__":
    unittest.main()
