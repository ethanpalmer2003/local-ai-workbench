"""Repo-wide UI contract audits: prose, polling and model label paths."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.checks.workbench import ui_contract


class UiContractTests(unittest.TestCase):
    def test_prose_audit_flags_a_sentence_in_a_served_ui_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "view.js"
            path.write_text("const label = 'This sentence explains the control.';\n", encoding="utf-8")
            issues = ui_contract._prose_issues([path])
        self.assertEqual(len(issues), 1)
        self.assertIn("explanatory UI sentence", issues[0])

    def test_prose_audit_keeps_model_prompts_out_of_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "practice.js"
            path.write_text("const prompt = 'Offer at most one brief correction when useful.';\n", encoding="utf-8")
            issues = ui_contract._prose_issues([path])
        self.assertEqual(issues, [])

    def test_hint_audit_flags_static_hint_and_allows_bound_status(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "view.html"
            path.write_text(
                '<p class="hint">Static explanatory text</p><p id="state" class="hint">Loading...</p>\n',
                encoding="utf-8",
            )
            issues = ui_contract._static_hint_issues([path])
        self.assertEqual(len(issues), 1)
        self.assertIn("static hint text", issues[0])

    def test_polling_audit_flags_data_refresh_and_allows_audio_flush(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "view.js"
            path.write_text(
                "timer = setInterval(() => refresh().catch(() => {}), 2500);\n"
                "timer = setInterval(flushMicrophone, 128);\n",
                encoding="utf-8",
            )
            issues = ui_contract._polling_issues([path])
        self.assertEqual(len(issues), 1)
        self.assertIn("explicit refresh", issues[0])

    def test_table_audit_flags_hardcoded_cell_spacing_and_alignment(self):
        issues = ui_contract._table_css_issues(
            "sample.css", "th, td { padding: 8px; text-align: center; vertical-align: top; }\n"
        )
        self.assertEqual(len(issues), 3)
        self.assertTrue(all("shared tokens" in issue for issue in issues))

    def test_style_audit_flags_hardcoded_control_font_and_radius_sizes(self):
        issues = ui_contract._style_issues(
            "sample.css", "button { min-height: 40px; padding: 8px 10px; font-size: 15px; border-radius: 9px; }\n"
        )
        self.assertEqual(len(issues), 4)
        self.assertTrue(all("shared" in issue for issue in issues))

    def test_live_ui_contract_audits_pass(self):
        self.assertEqual(ui_contract._prose_issues(), [])
        self.assertEqual(ui_contract._static_hint_issues(), [])
        self.assertEqual(ui_contract._polling_issues(), [])
        self.assertEqual(ui_contract._model_label_issues(), [])
        self.assertEqual(ui_contract._static_view_issues(), [])
        self.assertEqual(ui_contract._css_redundancy_issues(), [])
        self.assertEqual(ui_contract._listener_marker_issues(), [])
        self.assertEqual(ui_contract._table_search_issues(), [])
        self.assertEqual(ui_contract._table_consistency_issues(), [])
        self.assertEqual(ui_contract._style_contract_issues(), [])
        self.assertEqual(ui_contract._table_memory_unit_issues(), [])
        self.assertEqual(ui_contract._token_confirm_issues(), [])
        self.assertEqual(ui_contract._lan_exposure_issues(), [])
        self.assertEqual(ui_contract._framework_option_issues(), [])
        self.assertEqual(ui_contract._review_file_count_issues(), [])
        self.assertEqual(ui_contract._model_choice_label_issues(), [])
        self.assertEqual(ui_contract._ordering_issues(), [])


if __name__ == "__main__":
    unittest.main()
