"""A measured tuning bullet without a run citation is reported. A cited one is not."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.review.audit import uncited_numbers
from scripts.shared.io.paths import display_path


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
        self.assertEqual(found, [f"{display_path(path)}: - Decode measured 45.7 tok/s."])

    def test_main_fails_on_an_uncited_bullet_and_passes_clean(self):
        stream = io.StringIO()
        with patch.object(uncited_numbers, "_scan", return_value=["doc.md: - 45.7 tok/s"]), redirect_stdout(stream):
            status = uncited_numbers.main()
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] Uncited numbers", stream.getvalue())
        with patch.object(uncited_numbers, "_scan", return_value=[]), redirect_stdout(io.StringIO()):
            self.assertEqual(uncited_numbers.main(), 0)


if __name__ == "__main__":
    unittest.main()
