"""Workbench shell contracts: header controls and view tabs."""

import unittest

from scripts.launchers.workbench import server


class WorkbenchUiTests(unittest.TestCase):
    def test_workbench_header_has_short_modes_and_stage_model_picks(self):
        html = (server.UI_DIR / "index.html").read_text(encoding="utf-8")
        for stage in ("asr", "tts", "llm"):
            self.assertIn(f'class="stage-model" data-stage="{stage}"', html)
        self.assertIn('id="combination-select"', html)
        for name in ("load-combination", "reset-models", "refresh"):
            self.assertNotIn(f'id="{name}"', html)
        for name in ("settings-panel", "coding-controls", "coding-start", "coding-stop"):
            self.assertNotIn(f'id="{name}"', html)
        for label in ("Preload", "Load on first", "Per request", "Evictable", "Unloaded"):
            self.assertIn(f">{label}</option>", html)
        for old in ("on_demand_load", "On demand load", "On demand load and then unload", 'value="loaded"'):
            self.assertNotIn(old, html)
        self.assertNotIn('value="on_demand"', html)

    def test_eviction_priority_is_one_ordered_list_not_selectboxes(self):
        html = (server.UI_DIR / "index.html").read_text(encoding="utf-8")
        script = (server.UI_DIR / "settings.js").read_text(encoding="utf-8")
        self.assertNotIn("stage-priority", html)
        self.assertNotIn("stage-priority", script)
        self.assertNotIn("P1</option>", html)
        self.assertIn('id="eviction-order"', html)
        self.assertIn('id="eviction-order-summary"', html)
        self.assertIn('id="eviction-order-list"', html)
        self.assertIn("Top evicts first. Bottom stays longest.", html)
        self.assertIn("speechPriorityOrder", script)

    def test_no_not_in_use_tab(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("label: 'Not in use'", app)
        self.assertNotIn("label: 'Video'", app)
        self.assertIn("{ id: 'evidence', label: 'Evidence', group: 'main'", app)
        self.assertFalse((ui_dir / "views" / "notinuse.js").exists())
        self.assertFalse((ui_dir / "views" / "video.js").exists())

    def test_full_stack_test_tab_id_matches_its_label(self):
        app = (server.UI_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn("{ id: 'fullstacktest', label: 'Full stack test', group: 'tests'", app)
        self.assertNotIn("speechtest", app)

    def test_links_tab_lists_workbench_and_framework_uis(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        view = (ui_dir / "views" / "links.js").read_text(encoding="utf-8")
        self.assertIn("{ id: 'links', label: 'Links', group: 'main'", app)
        self.assertIn("Workbench UIs", view)
        self.assertIn("Framework UIs", view)
        self.assertIn("Gateway (phone)", view)
        self.assertIn("Proxy (PC)", view)
        self.assertIn("Direct (PC)", view)

    def test_harnesses_tab_lists_web_and_terminal_harnesses(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        self.assertIn("{ id: 'harnesses', label: 'Harnesses', group: 'main'", app)
        self.assertIn("/api/harnesses", api_script)
        harness_script = (ui_dir / "views" / "harnesses.js").read_text(encoding="utf-8")
        self.assertIn("Restart", harness_script)
        self.assertIn("restart.disabled = !running", harness_script)
        self.assertIn("row.default_routes", harness_script)
        self.assertTrue((ui_dir / "views" / "harnesses.js").is_file())
