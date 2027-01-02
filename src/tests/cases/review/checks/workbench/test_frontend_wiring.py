"""Front-end wiring reads the emitted settings keys from the tree, not from a truncated text block."""

import tempfile
import unittest
from pathlib import Path

from src.config import launcher_profiles as profile_cfg
from src.review.checks.workbench import frontend_core, frontend_wiring


class InactiveFolderTests(unittest.TestCase):
    def test_inactive_frameworks_and_harnesses_have_their_own_folder(self):
        self.assertEqual(frontend_wiring.workbench_inactive_folder_issues(), [])


class ErrorSurfaceTests(unittest.TestCase):
    def test_workbench_errors_surface_in_the_page(self):
        self.assertEqual(frontend_wiring.workbench_error_surface_issues(), [])


class EmittedKeyTests(unittest.TestCase):
    def test_a_flat_settings_object_yields_its_keys(self):
        source = 'html = json.dumps({"port": 1, "mode": "streaming"})\n'
        self.assertEqual(frontend_core.literal_keys(source), ({"port", "mode"}, False))

    def test_a_nested_dict_does_not_cut_the_block_short(self):
        source = 'html = json.dumps({"outer": {"inner": 1}, "tail": True})\n'
        self.assertEqual(frontend_core.literal_keys(source), ({"outer", "tail"}, False))

    def test_an_expansion_is_reported_so_its_keys_can_be_resolved(self):
        keys, expands = frontend_core.literal_keys('html = json.dumps({"port": 1, **defaults()})\n')
        self.assertEqual(keys, {"port"})
        self.assertTrue(expands)

    def test_another_dump_call_is_not_the_settings_object(self):
        source = 'pickle = json.dumps(value)\nhtml = json.dumps({"port": 1})\n'
        self.assertEqual(frontend_core.literal_keys(source), ({"port"}, False))

    def test_unparsable_source_yields_nothing(self):
        self.assertEqual(frontend_core.literal_keys("html = json.dumps({"), (set(), False))

    def test_backend_owned_literals_include_stage_model_values_and_combinations(self):
        owners = frontend_wiring._backend_owned_literals(
            item for item in frontend_wiring.stages.COMBINATIONS if item not in frontend_wiring.stages.STAGES
        )
        self.assertIn(profile_cfg.default_videogen_model(), owners)
        self.assertIn("llm-tts-image", owners)
        self.assertIn("bin/windows/browser/comfyui/launch_comfyui.bat", owners)
        self.assertIn("/gateway/sdcpp/", owners)
        self.assertIn("/practice/language/", owners)

    def test_backend_owned_literals_include_coding_rows_and_modes(self):
        metadata = frontend_wiring.ui_metadata.ui_metadata()
        owners = frontend_wiring._backend_owned_literals(
            item for item in frontend_wiring.stages.COMBINATIONS if item not in frontend_wiring.stages.STAGES
        )
        labels = frontend_wiring._backend_owned_labels()
        coding = metadata["coding"][0]
        self.assertIn(coding["model"], owners)
        self.assertIn(coding["title"], labels)
        self.assertEqual(metadata["default_mode"], metadata["coding"][0]["mode"])

    def test_a_hardcoded_backend_label_is_reported(self):
        labels = frontend_wiring._backend_owned_labels()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "view.js"
            path.write_text("const title = 'LLM: Multilingual';\n", encoding="utf-8")
            issues = frontend_core.label_literal_issues([path], labels)
        self.assertEqual(len(issues), 1)
        self.assertIn("hardcoded backend label", issues[0])

    def test_a_backend_owned_literal_in_workbench_ui_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "view.js"
            path.write_text("const combination = 'llm-tts-image';\n", encoding="utf-8")
            issues = frontend_core.literal_issues([path], {"llm-tts-image": "stages.COMBINATIONS"})
        self.assertEqual(len(issues), 1)
        self.assertIn("hardcoded backend value", issues[0])

    def test_an_api_path_outside_api_js_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "view.js"
            path.write_text("fetch('/api/ui');\n", encoding="utf-8")
            issues = frontend_core.literal_issues([path], {})
        self.assertEqual(len(issues), 1)
        self.assertIn("API path outside api.js", issues[0])

    def test_a_ui_route_outside_api_metadata_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "view.js"
            path.write_text("const route = '/practice/language/?embed=workbench';\n", encoding="utf-8")
            issues = frontend_core.literal_issues([path], {})
        self.assertTrue(any("UI route outside" in issue for issue in issues))

    def test_view_tabs_in_workbench_html_are_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "index.html"
            path.write_text('<button data-view="overview">Overview</button>\n', encoding="utf-8")
            issues = frontend_core.literal_issues([path], {})
        self.assertEqual(len(issues), 1)
        self.assertIn("view tabs are rendered from app.js", issues[0])

    def test_workbench_html_shares_one_page_container(self):
        self.assertEqual(frontend_wiring._html_container_issues(), [])

    def test_workbench_groups_mirror_backend_stages_and_default_frameworks(self):
        self.assertEqual(frontend_wiring._workbench_group_issues(), [])
        self.assertEqual(frontend_wiring._frontend_surface_duplication_issues(), [])
        self.assertEqual(frontend_wiring._python_surface_duplication_issues(), [])
        self.assertEqual(frontend_wiring._workbench_naming_issues(frontend_wiring.ui_metadata.ui_metadata()), [])
        self.assertEqual(frontend_wiring._workbench_endpoint_issues(), [])
        self.assertEqual(frontend_wiring._workbench_workspace_issues(), [])
        self.assertEqual(frontend_wiring.workbench_harness_issues(), [])
        self.assertEqual(frontend_wiring.workbench_measurement_issues(), [])
        self.assertEqual(frontend_wiring.workbench_evidence_issues(), [])
        self.assertEqual(frontend_wiring.workbench_usage_issues(), [])
        self.assertEqual(frontend_wiring.workbench_settings_layout_issues(), [])
        self.assertEqual(frontend_wiring.workbench_view_row_issues(), [])
        self.assertEqual(frontend_wiring.workbench_shared_table_issues(), [])
        self.assertEqual(frontend_wiring.workbench_review_issues(), [])
        self.assertEqual(frontend_wiring.workbench_media_choice_issues(), [])
        self.assertEqual(frontend_wiring.workbench_name_order_issues(), [])
        self.assertEqual(frontend_wiring.workbench_route_order_issues(), [])
        self.assertEqual(frontend_wiring.workbench_display_timing_issues(), [])
        self.assertEqual(frontend_wiring.workbench_speech_asset_issues(), [])
        self.assertEqual(frontend_wiring.workbench_old_link_issues(), [])
        missing = frontend_wiring.workbench_unit_toggle_issues(
            frontend_wiring.ui_metadata.ui_metadata(), "<html>", "", "", ""
        )
        self.assertTrue(any("header" in issue for issue in missing))

    def test_label_order_audit_requires_broad_specific(self):
        from src.review.checks.workbench import frontend_checks

        self.assertIsNotNone(frontend_checks.label_order_issue("LLM engines"))
        self.assertIsNotNone(frontend_checks.label_order_issue("Coding LLM"))
        self.assertIsNone(frontend_checks.label_order_issue("Engines: LLM"))
        self.assertIsNone(frontend_checks.label_order_issue("ASR"))
        self.assertIsNone(frontend_checks.label_order_issue("UI: Llama"))
        self.assertIsNotNone(frontend_checks.view_row_size_issue("data", 6))
        self.assertIsNone(frontend_checks.view_row_size_issue("data", 5))

    def test_route_order_audit_requires_broad_first_paths(self):
        from src.review.checks.workbench import frontend_checks

        legacy = "/" + "compare-tts" + "/"
        self.assertIsNotNone(frontend_checks.route_order_issue("TTS: Compare", legacy))
        self.assertIsNotNone(frontend_checks.route_order_issue("TTS: Compare", "/tts/compare/?embed=workbench"))
        self.assertIsNone(frontend_checks.route_order_issue("TTS: Compare", "/tts/compare/"))
        self.assertIsNone(frontend_checks.route_order_issue("UI: Llama", "/ui/llama/"))

    def test_settings_outside_top_right_controls_are_reported(self):
        html = '<header><div class="tab-row"><button id="model-settings-toggle"></button></div></header>'
        issues = frontend_wiring.settings_layout_issues(html, "settings.js")
        self.assertTrue(any("top-right controls" in issue for issue in issues))

    def test_nonlocal_provider_literals_are_reported(self):
        providers: list[dict[str, object]] = [{"id": "openrouter", "label": "OpenRouter"}]
        self.assertEqual(frontend_wiring.nonlocal_provider_literal_issues("row.label", providers), [])
        issues = frontend_wiring.nonlocal_provider_literal_issues("const label = 'OpenRouter';", providers)
        self.assertTrue(any("hardcodes provider label" in issue for issue in issues))

    def test_frontend_surface_literals_are_caught(self):
        tokens = frontend_wiring._surface_tokens()
        label_hits = frontend_wiring._surface_literal_hits("const title = 'TTS: Compare';\n", tokens)
        self.assertEqual(
            [(token, owner) for _line, token, owner in label_hits], [("TTS: Compare", "speech page label")]
        )
        route_hits = frontend_wiring._surface_literal_hits(
            "const href = '/practice/language/?embed=workbench';\n", tokens
        )
        self.assertTrue(any(surface == "/practice/language/" for _line, surface, _owner in route_hits))
        html_hits = frontend_wiring._html_surface_hits("<h1>Test: Full stack</h1><p>Images cleared.</p>", tokens)
        self.assertEqual(
            [(token, owner) for _line, token, owner in html_hits], [("Test: Full stack", "speech page label")]
        )

    def test_python_surface_literals_need_one_owner(self):
        with tempfile.TemporaryDirectory() as folder:
            first = Path(folder) / "first.py"
            second = Path(folder) / "second.py"
            first.write_text("ROUTE = '/tts/compare/'\n", encoding="utf-8")
            second.write_text("ROUTE = '/tts/compare/'\n", encoding="utf-8")
            owners = frontend_wiring._python_surface_owners([first, second], ["/tts/compare/"])
        self.assertEqual(len(owners["/tts/compare/"]), 2)

    def test_surface_name_aliases_are_reported(self):
        issues = frontend_wiring._surface_naming_issues(
            [{"id": "practice", "label": "Language practice"}],
            {"practice": "/practice", "practice_page": "/practice"},
            [{"id": "practice", "label": "Language practice", "href": "/practice"}],
        )
        self.assertTrue(any("must use the same name" in issue for issue in issues))
        self.assertTrue(any("duplicate page alias" in issue for issue in issues))

    def test_tabs_and_header_settings_do_not_need_duplicate_links_rows(self):
        issues = frontend_wiring._surface_naming_issues(
            [{"id": "practice", "label": "Practice"}],
            {"practice": "/practice", "settingsmodel": "/settings/model/", "uillama": "/ui/llama/"},
            [{"id": "uillama", "label": "UI: Llama", "href": "/ui/llama/"}],
        )
        self.assertEqual(issues, [])

    def test_workspace_service_owners_are_distinct_from_stage_names(self):
        from src.launchers.shared.services import service_lifecycle
        from src.launchers.speech.asr.shared import practice_runtime

        self.assertFalse(set(practice_runtime.LIFECYCLE_SERVICE_OWNERS) & set(service_lifecycle.STAGES))

    def test_harness_default_provider_is_polystrata(self):
        from src.download.frameworks.framework_catalog import active_harness_ids
        from src.launchers import coding_local

        self.assertEqual(coding_local.default_framework(), "polystrata")
        self.assertEqual(coding_local.default_provider_id(), "polystrata")
        for removed in ("goose", "opencode", "paseo"):
            self.assertNotIn(removed, active_harness_ids())


if __name__ == "__main__":
    unittest.main()
