"""Workbench shell contracts: header controls and view tabs."""

import re
import subprocess
import unittest

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.workbench import harnesses, server, ui_metadata
from scripts.tests.shared.model_free import fixture_processes


class WorkbenchUiTests(unittest.TestCase):
    def test_workbench_header_renders_stages_from_backend_metadata(self):
        html = (server.UI_DIR / "index.html").read_text(encoding="utf-8")
        script = (server.UI_DIR / "settings.js").read_text(encoding="utf-8")
        self.assertIn('id="stage-rows"', html)
        self.assertIn('id="combination-select"', html)
        self.assertNotIn('data-stage="', html)
        for label in ("Preload", "Load on first", "Per request", "Evictable", "Unloaded"):
            self.assertNotIn(f">{label}</option>", html)
        self.assertIn("uiMetadata?.stages", script)
        self.assertIn("uiMetadata?.stage_modes", script)
        self.assertIn("lifecycle?.stages", script)
        for name in ("load-combination", "reset-models", "refresh"):
            self.assertNotIn(f'id="{name}"', html)
        for name in ("settings-panel", "coding-controls", "coding-start", "coding-stop"):
            self.assertNotIn(f'id="{name}"', html)
        for old in ("on_demand_load", "On demand load", "On demand load and then unload", 'value="loaded"'):
            self.assertNotIn(old, html)
        self.assertNotIn('value="on_demand"', html)

    def test_image_and_video_stages_are_selectable(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        script = (ui_dir / "settings.js").read_text(encoding="utf-8")
        speech_html = (ui_dir / "speech" / "speech.html").read_text(encoding="utf-8")
        rows = {row["id"]: row for row in ui_metadata.ui_metadata()["stages"]}
        for stage in ("image", "videogen"):
            self.assertEqual(rows[stage]["control"], "select")
            self.assertTrue(rows[stage]["model"])
        self.assertIn('id="stage-rows"', html)
        self.assertIn("row.control === 'select'", script)
        self.assertIn("row.control === 'model'", script)
        self.assertIn('id="image-backend"', speech_html)
        self.assertIn('id="video-backend"', speech_html)

    def test_eviction_priority_is_one_ordered_list_not_selectboxes(self):
        html = (server.UI_DIR / "index.html").read_text(encoding="utf-8")
        script = (server.UI_DIR / "settings.js").read_text(encoding="utf-8")
        self.assertNotIn("stage-priority", html)
        self.assertNotIn("stage-priority", script)
        self.assertNotIn("P1</option>", html)
        self.assertIn('id="eviction-order"', html)
        self.assertIn('id="eviction-order-summary"', html)
        self.assertIn('id="eviction-order-list"', html)
        self.assertNotIn("Top evicts first", html)
        self.assertIn("speechPriorityOrder", script)

    def test_refresh_reloads_backend_metadata_and_current_view_without_polling(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        self.assertIn('id="refresh-workbench"', html)
        self.assertIn("api.refresh()", app)
        self.assertIn("refreshSettings", app)
        self.assertIn("export async function refresh", settings)
        for source in (app, api_script, settings):
            self.assertNotIn("setInterval(", source)
        self.assertNotIn("ttlFor", api_script)

    def test_ui_has_no_explanatory_sentences(self):
        ui_dir = server.UI_DIR
        harness_script = (ui_dir / "views" / "harnesses.js").read_text(encoding="utf-8")
        links_script = (ui_dir / "views" / "links.js").read_text(encoding="utf-8")
        self.assertNotIn("On the phone open", harness_script)
        self.assertNotIn("bound to loopback", harness_script)
        self.assertNotIn("Gateway links require", links_script)
        self.assertIn("resourceRows", harness_script)

    def test_header_reports_gpu_and_ram_totals(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="gpu-memory"', html)
        self.assertIn('id="ram-memory"', html)
        self.assertIn("gpu.total_mb", app)
        self.assertIn("status.ram", app)
        self.assertIn("memorySummary('RAM'", app)

    def test_tables_name_their_default_order_and_current_sort(self):
        ui_dir = server.UI_DIR
        components = (ui_dir / "components.js").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        self.assertIn("TABLE_SCHEMAS", components)
        self.assertIn("redrawSchema", components)
        self.assertIn("defaultSort", components)
        self.assertIn("Default order:", components)
        self.assertIn("Current order:", components)
        self.assertIn("Reset sorting", components)
        self.assertIn("setPageQuery", components)
        self.assertIn("registerPageFilter", components)
        self.assertIn("entry.searchText.includes(query)", components)
        self.assertIn("No matching rows", components)
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="page-search"', html)
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        self.assertIn("setPageQuery(pageSearch.value)", app)
        self.assertNotIn("type: 'search'", components)
        models = (ui_dir / "views" / "models.js").read_text(encoding="utf-8")
        self.assertNotIn("type: 'search'", models)
        self.assertIn(".table-toolbar { display: flex; align-items: center; justify-content: flex-start;", styles)

    def test_slider_panels_share_one_shell_and_models_use_end_framework_labels(self):
        ui_dir = server.UI_DIR
        css = (ui_dir / "styles.css").read_text(encoding="utf-8")
        speech = (ui_dir / "speech" / "speech.css").read_text(encoding="utf-8")
        stages = {row["id"]: row for row in ui_metadata.ui_metadata()["stages"]}
        self.assertIn("bottom: auto; max-height: 96vh;", css)
        self.assertIn(".slider-panel { width: min(720px, 96vw);", css)
        self.assertNotIn("#model-settings-panel { width:", css)
        self.assertIn(".settings-embed-frame { display: block; flex: none; width: 100%; min-height: 0;", css)
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        self.assertIn("new ResizeObserver(fit)", settings)
        self.assertIn("syncPanelScrollLock()", settings)
        self.assertIn("embed.panel.scrollBy", settings)
        self.assertIn("html.panel-open, html.panel-open body { overflow: hidden; }", css)
        self.assertIn("overscroll-behavior: contain;", css)
        self.assertIn(
            "html[data-view=settings] :is(input,select,textarea,.framework-display) { background:var(--panel-2);",
            speech,
        )
        self.assertIn("html[data-view=settings] label { gap:4px; font-size:var(--font-sm); color:var(--dim); }", speech)
        self.assertIn("html[data-view=settings] fieldset :is(.controls,.fixed-fields) { display:contents; }", speech)
        self.assertIn("html[data-view=settings] #settings fieldset { display:flex; flex-wrap:wrap;", speech)
        self.assertIn(".table-wrap .stage-model { width: 13rem;", css)
        self.assertGreater(stages["asr"]["framework_options"], 1)
        self.assertEqual(stages["image"]["framework_options"], 2)
        self.assertEqual(stages["videogen"]["framework_options"], 1)
        self.assertEqual({runtime for _key, _label, runtime in profile_cfg.IMAGE_CHOICES}, {"sd.cpp", "ComfyUI"})

    def test_media_defaults_and_seed_are_standardized(self):
        from scripts.config import launcher_speech

        ui_dir = server.UI_DIR
        self.assertEqual(profile_cfg.DEFAULT_SEED, 42)
        self.assertEqual(launcher_speech.SDCPP_REQUEST_DEFAULTS["seed"], 42)
        for defaults in (
            *profile_cfg.IMAGE_GENERATION_DEFAULTS.values(),
            *profile_cfg.VIDEO_GENERATION_DEFAULTS.values(),
        ):
            self.assertEqual(defaults["seed"], 42)
        image_defaults = ui_metadata.ui_metadata()["image_defaults"]["nova3d-q4"]
        self.assertEqual(image_defaults["width"], 832)
        self.assertEqual(image_defaults["height"], 1216)
        self.assertEqual(image_defaults["seed"], 42)
        self.assertEqual(image_defaults["clip_skip"], 2)
        html = (ui_dir / "speech" / "speech.html").read_text(encoding="utf-8")
        practice = (ui_dir / "speech" / "practice-models.js").read_text(encoding="utf-8")
        video = (ui_dir / "shared" / "browser" / "video_generation.js").read_text(encoding="utf-8")
        self.assertIn('id="video-seed"', html)
        self.assertIn("applyMediaDefaults(catalog)", practice)
        self.assertIn("['video-seed', 'seed']", video)

    def test_model_settings_hides_backend_and_compacts_media_numbers(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "speech" / "speech.html").read_text(encoding="utf-8")
        speech_css = (ui_dir / "speech" / "speech.css").read_text(encoding="utf-8")
        self.assertIn('<label class="media-backend">Backend<select id="image-backend">', html)
        self.assertIn('<label class="media-backend">Backend<select id="video-backend">', html)
        self.assertIn("html[data-view=settings] #media-test .media-backend { display:none!important; }", speech_css)
        self.assertNotIn("html[data-view=settings] #settings { display:none!important; }", speech_css)
        self.assertIn("html[data-view=settings] #settings { order:6; }", speech_css)
        self.assertIn("html[data-view=settings] #workspace-options,", speech_css)
        self.assertNotIn('id="settings-toggle"', html)
        self.assertNotIn('id="settings-panel"', html)
        self.assertNotIn('id="settings-backdrop"', html)
        self.assertLess(html.index('id="model-settings"'), html.index('<details id="settings">'))
        self.assertLess(html.index('<details id="settings">'), html.index('id="lifecycle-note"'))
        self.assertIn(
            '#workspace-options input[type="number"], #media-test input[type="number"], '
            '#settings input[type="number"] { width: 4.5rem; }',
            speech_css,
        )
        self.assertIn("field-sizing: content; resize: vertical;", speech_css)
        self.assertIn('<label>Seed<input id="seed" type="number" min="0" step="1" placeholder="Default"></label>', html)
        self.assertIn('<textarea id="extra" rows="1"', html)
        self.assertNotIn('placeholder="Server default"', html)
        self.assertNotIn('placeholder="Workflow default"', html)
        self.assertNotIn('placeholder="Model default"', html)
        self.assertIn('id="image-width" type="number" min="64" step="64" placeholder="Default"', html)
        self.assertIn('id="video-resolution" type="number" min="64" step="64" placeholder="Default"', html)

    def test_slider_value_sits_in_the_header_row(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "speech" / "speech.html").read_text(encoding="utf-8")
        shared = (ui_dir / "shared" / "io.css").read_text(encoding="utf-8")
        self.assertIn('class="asr-silence slider-field"', html)
        self.assertIn(
            '<span class="slider-head"><span>Silence before send</span>'
            '<output id="asr-silence-value">700 ms</output></span>',
            html,
        )
        self.assertIn(".slider-field { display: grid;", shared)
        self.assertIn(".slider-head { display: flex; align-items: baseline; justify-content: space-between;", shared)
        self.assertIn(".slider-head output { color: var(--dim);", shared)

    def test_table_headers_stay_horizontal(self):
        styles = (server.UI_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIn("white-space: nowrap; overflow-wrap: normal;", styles)
        self.assertIn("white-space: nowrap;", styles)
        self.assertIn(".table-wrap th { position: sticky; top: 0; z-index: 2; background: var(--panel); }", styles)
        self.assertIn(".table-wrap table { margin: 0 10px 10px 0; }", styles)
        self.assertIn(
            ".table-wrap { width: fit-content; max-width: 100%; min-width: 0; max-height: 70vh; overflow: auto;", styles
        )

    def test_tables_shrink_to_their_content(self):
        styles = (server.UI_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".table-wrap { width: fit-content;", styles)
        self.assertIn(".card { width: fit-content; max-width: 100%;", styles)
        self.assertNotIn("min-width: 100%", styles)
        self.assertIn("table { width: auto; max-width: none;", styles)
        self.assertIn(".table-wrap td { white-space: nowrap; }", styles)
        for path in server.UI_DIR.rglob("*.js"):
            if "speech" in path.parts or path.name == "markdown.js":
                continue
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("<table", source, path.name)
            self.assertNotIn("createElement('table')", source, path.name)

    def test_repeated_table_columns_are_defined_once(self):
        ui_dir = server.UI_DIR
        models = (ui_dir / "views" / "models.js").read_text(encoding="utf-8")
        docs = (ui_dir / "views" / "docs.js").read_text(encoding="utf-8")
        components = (ui_dir / "components.js").read_text(encoding="utf-8")
        self.assertIn("MEASUREMENT_COLUMNS", models)
        self.assertIn("MODEL_COLUMNS", models)
        self.assertIn("MEDIA_MODEL_COLUMNS", models)
        self.assertIn("FILE_MODEL_COLUMNS", models)
        self.assertIn("LLM_TEST_COLUMNS", models)
        self.assertIn("api.llmTestData()", models)
        self.assertIn("'platform'", models)
        self.assertIn("'decode'", models)
        self.assertIn("'prefill'", models)
        self.assertIn("LLMs (${llmRows.length})", models)
        self.assertNotIn("Unmerged models", models)
        self.assertNotIn("Catalog models", models)
        self.assertIn("'platform'", models)
        self.assertIn("ui.model_groups", models)
        self.assertIn("model.group === group.id", models)
        self.assertIn("group.media_columns", models)
        self.assertIn("`${group.title} (${cells.length})`", models)
        self.assertIn("filesText(model)", models)
        self.assertIn("model.files.join", models)
        self.assertIn("notesCell(model.notes)", models)
        self.assertIn("'date'", models)
        self.assertIn("dateText(row.updated)", models)
        self.assertIn("dateText(model.datetime)", models)
        self.assertIn("dateText(row.date)", models)
        self.assertIn("text_encoder", models)
        self.assertIn("diffusion", models)
        self.assertIn("DOCUMENT_COLUMNS", docs)
        self.assertIn("MERGE_COLUMNS", docs)
        self.assertIn("'title'", docs)
        self.assertIn("document.title", docs)
        self.assertIn("document.reader", docs)
        self.assertIn("renderYaml", docs)
        yaml_script = (ui_dir / "yaml.js").read_text(encoding="utf-8")
        self.assertIn("export function renderYaml", yaml_script)
        self.assertIn("yaml-code", yaml_script)
        self.assertIn("yaml-key", yaml_script)
        self.assertIn("['title', 'ttl']", components)

    def test_no_not_in_use_tab(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertIn("evidence", views)
        self.assertEqual(views["evidence"]["label"], "Evidence")
        self.assertNotIn("benchmarks", views)
        self.assertFalse((ui_dir / "views" / "benchmarks.js").exists())
        self.assertNotIn("not-in-use", views)
        self.assertNotIn("Not in use", {row["label"] for row in views.values()})
        self.assertNotIn("Video", {row["label"] for row in views.values()})
        self.assertNotIn("label: 'Not in use'", app)
        self.assertNotIn("label: 'Video'", app)
        self.assertFalse((ui_dir / "views" / "notinuse.js").exists())
        self.assertFalse((ui_dir / "views" / "video.js").exists())

    def test_full_stack_test_tab_id_matches_its_label(self):
        app = (server.UI_DIR / "app.js").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["fullstacktest"]["label"], "Full stack test")
        self.assertEqual(views["fullstacktest"]["group"], "tests")
        self.assertNotIn("label: 'Full stack test'", app)
        self.assertNotIn("speechtest", app)

    def test_taxonomy_tab_reads_the_taxonomy_payload(self):
        from scripts.config.shared import framework_taxonomy as taxonomy
        from scripts.download.frameworks import framework_catalog
        from scripts.launchers.workbench import taxonomy_view

        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["taxonomy"]["label"], "Taxonomy")
        self.assertEqual(views["taxonomy"]["group"], "data")
        payload = taxonomy_view.payload()
        self.assertEqual(payload["targets"], ["windows", "linux"])
        self.assertEqual(payload["header"], "Targets: Windows, Linux")
        sections = {row["id"]: row for row in payload["sections"]}
        self.assertEqual(list(sections), ["purposes", "frameworks", "tools", "harnesses", "skipped"])
        self.assertTrue(all(section["open"] for section in payload["sections"]))
        self.assert_open_defaults(payload)
        parents = {row["id"]: row for row in sections["purposes"]["children"]}
        self.assertEqual(set(parents), {"llm", "speech", "media"})
        self.assert_purpose_tree(parents, taxonomy)
        framework_leaves = {row["id"]: row for row in sections["frameworks"]["children"]}
        self.assert_framework_tree(parents, framework_leaves)
        self.assert_no_same_collapse(payload)
        tool_leaves = {row["id"]: row for row in sections["tools"]["children"]}
        self.assertEqual(
            [row["title"] for row in tool_leaves["chat-interfaces"]["children"]], ["koboldcpp", "tools/open-webui"]
        )
        self.assertNotIn("llamacpp", {row["id"] for row in sections["tools"]["children"]})
        harnesses = {row["id"]: row for row in sections["harnesses"]["children"]}
        self.assertEqual(set(harnesses), set(taxonomy.HARNESSES))
        skipped = {row["title"] for row in sections["skipped"]["children"]}
        self.assertIn("comfyui/rocm", skipped)
        for tool in framework_catalog.TOOLS:
            section, leaf, owner = taxonomy.component_owner(tool.name)
            self.assertIn(section, {"frameworks", "tools", "harnesses"})
            self.assertTrue(leaf and owner)
        self.assert_taxonomy_markup()

    def assert_open_defaults(self, payload):
        def check_open_defaults(node):
            if node["kind"] in {"section", "parent"}:
                self.assertTrue(node["open"], node["id"])
            else:
                self.assertFalse(node["open"], node["id"])
            for child in node.get("children", []):
                check_open_defaults(child)

        for section in payload["sections"]:
            check_open_defaults(section)

    def assert_purpose_tree(self, parents, taxonomy):
        llm = {row["id"]: row for row in parents["llm"]["children"]}
        coding = llm["llm-coding"]
        self.assertEqual(coding["children"], [])
        coding_states = {badge["text"]: badge["state"] for badge in coding["badges"]}
        self.assertEqual(coding_states[taxonomy.default_framework("llm-coding", "windows")], "default")
        self.assertEqual(coding_states["llamacpp"], "active")
        self.assertEqual(coding_states["strata"], "inactive")
        self.assertEqual(coding_states["rustingstrata"], "inactive")
        self.assertNotIn("koboldcpp", coding_states)
        chat = llm["llm-chat"]
        self.assertEqual({badge["text"] for badge in chat["badges"]}, {"llamacpp", "polystrata"})
        ranks = {"default": 0, "active": 1, "inactive": 2}
        for parent in parents.values():
            for leaf in parent["children"]:
                states = [ranks[badge["state"]] for badge in leaf["badges"]]
                self.assertEqual(states, sorted(states), leaf["id"])
        media = {row["id"]: row for row in parents["media"]["children"]}
        video_badges = [badge["text"] for badge in media["videogen"]["badges"]]
        self.assertEqual(video_badges, ["comfyui · Windows default", "sdcpp", "comfyui · Linux inactive"])

    def assert_framework_tree(self, parents, framework_leaves):
        for family_id, parent in parents.items():
            self.assertEqual(framework_leaves[family_id]["title"], parent["title"])
        self.assertEqual(framework_leaves["llm"]["title"], "LLM inference engines")
        llm_engines = {row["id"]: row for row in framework_leaves["llm"]["children"]}
        for engine in ("llamacpp", "polystrata", "strata", "avalon", "loom", "rustingstrata"):
            self.assertIn(engine, llm_engines)
        self.assertNotIn("koboldcpp", llm_engines)
        self.assertTrue(llm_engines["llamacpp"]["children"])
        self.assertEqual(llm_engines["avalon"]["children"], [])
        self.assertEqual(llm_engines["polystrata"]["children"], [])
        media_engines = {row["id"]: row for row in framework_leaves["media"]["children"]}
        self.assertEqual(
            [badge["text"] for badge in media_engines["comfyui"]["badges"]], ["Windows active", "Linux inactive"]
        )

    def assert_no_same_collapse(self, payload):
        def check_no_same_collapse(node):
            children = node.get("children") or []
            if len(children) == 1:
                self.assertNotEqual(node["title"].casefold(), children[0]["title"].casefold())
            for child in children:
                check_no_same_collapse(child)

        for section in payload["sections"]:
            check_no_same_collapse(section)

    def assert_taxonomy_markup(self):
        taxonomy_js = (server.UI_DIR / "views" / "taxonomy.js").read_text(encoding="utf-8")
        self.assertIn("renderNode", taxonomy_js)
        self.assertIn("taxonomy-node", taxonomy_js)
        self.assertIn("payload.sections", taxonomy_js)
        self.assertIn("Open all", taxonomy_js)
        self.assertIn("Close all", taxonomy_js)
        self.assertIn("setAllOpen", taxonomy_js)
        self.assertIn("registerPageFilter", taxonomy_js)
        self.assertNotIn("resourceTable", taxonomy_js)
        styles = (server.UI_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".taxonomy-tree .taxonomy-children", styles)
        self.assertIn(".taxonomy-tree details > summary::before", styles)
        self.assertIn(".taxonomy-tree details[open] > summary::before", styles)
        for state in ("default", "active", "inactive"):
            self.assertIn(f'.state-chip[data-state="{state}"]', styles)
        self.assertIn('.state-chip[data-state="inactive"] { color: var(--bad);', styles)

    def test_docs_tab_reviews_tracked_markdown(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        view = (ui_dir / "views" / "docs.js").read_text(encoding="utf-8")
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["docs"]["label"], "Docs")
        self.assertEqual(views["docs"]["group"], "data")
        self.assertNotIn("label: 'Docs'", app)
        markdown_script = (ui_dir / "markdown.js").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        self.assertIn("api.docs()", view)
        self.assertIn("        label,\n", view)
        self.assertNotIn("'Docs'", view)
        self.assertIn("list-detail", view)
        self.assertIn("detail-pane", view)
        self.assertIn("renderMarkdown", view)
        self.assertIn("markdown-body", view)
        self.assertIn("export function renderMarkdown", markdown_script)
        self.assertIn(".markdown-body", styles)
        self.assertIn("payload.categories", view)
        self.assertIn("payload.evaluation", view)
        self.assertIn("Merge candidates", view)
        self.assertIn("docs: () => getJson('/api/docs')", api_script)

    def test_lan_state_reports_bound_host_and_public_route(self):
        bound = harnesses.lan_state("lan-host", 5099, "lan-host")
        loopback = harnesses.lan_state("127.0.0.1", 5099, "lan-host")
        self.assertTrue(bound["lan_bound"])
        self.assertEqual(bound["lan_url"], "http://lan-host:5099/")
        self.assertEqual(bound["public_routes"], ["/language-practice"])
        self.assertFalse(loopback["lan_bound"])
        self.assertEqual(loopback["lan_url"], "")
        self.assertEqual(loopback["public_routes"], [])

    def test_framework_status_uses_active_and_inactive_only(self):
        components = (server.UI_DIR / "components.js").read_text(encoding="utf-8")
        self.assertIn("const inactive = { text: 'inactive', active: false, rank: 0 };", components)
        self.assertIn("const active = { text: 'active', active: true, rank: 2 };", components)
        self.assertNotIn("'not started'", components)
        self.assertNotIn("'stopped'", components)
        self.assertNotIn("'running'", components)
        self.assertNotIn("'ready'", components)
        self.assertNotIn("'listening'", components)

    def test_links_tab_lists_workbench_and_framework_uis(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        links = (ui_dir / "views" / "links.js").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["links"]["label"], "Links")
        self.assertEqual(views["links"]["group"], "main")
        self.assertIn("links: links.render", app)
        self.assertNotIn("uiMetadata?.links", settings)
        self.assertNotIn("Detail", links)
        self.assertIn("LINK_COLUMNS = ['Resource', 'LAN', 'Proxy', 'Direct', 'Framework']", links)
        self.assertIn("workbench.lan_url", links)
        self.assertIn("title: href", links)
        self.assertIn("linkAnchor('LAN'", links)
        self.assertIn("linkAnchor('Proxy'", links)
        self.assertIn("linkAnchor('Direct'", links)
        self.assertIn("frameworkStatus(service, state)", links)
        self.assertIn("toggleButton(status.text", links)
        self.assertNotIn("serviceActionButtons", links)
        self.assertIn("resourceRows(holder, entries, LINK_COLUMNS)", links)
        workbench_rows = {row["id"] for row in ui_metadata.ui_metadata()["links"]["workbench"]}
        self.assertEqual(workbench_rows, {"llama_ui", "kobold_lite"})
        self.assertNotIn("modelsettings", workbench_rows)
        self.assertNotIn("language-practice", workbench_rows)
        self.assertNotIn("fullstacktest", workbench_rows)
        self.assertNotIn("compare-tts", workbench_rows)

    def test_link_only_pages_are_on_the_links_tab_not_the_test_tabs(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        tests = (ui_dir / "views" / "tests.js").read_text(encoding="utf-8")
        for view_id, label in (
            ("practicepage", "Language practice page"),
            ("llamaui", "Llama UI"),
            ("openwebui", "Open WebUI"),
            ("koboldlite", "Kobold Lite"),
        ):
            self.assertNotIn(f"id: '{view_id}'", app)
            self.assertNotIn(label, app)
        self.assertNotIn("renderLink", tests)
        links_api = (ui_dir.parent / "ui_links.py").read_text(encoding="utf-8")
        self.assertIn("llama_ui", links_api)
        self.assertIn("kobold_lite", links_api)
        self.assertIn("openwebui", links_api)

    def test_services_controls_live_in_the_runtime_table(self):
        ui_dir = server.UI_DIR
        components = (ui_dir / "components.js").read_text(encoding="utf-8")
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        self.assertFalse((ui_dir / "views" / "services.js").exists())
        self.assertIn("toggleButton", components)
        self.assertIn("frameworkStatus", components)
        self.assertIn("toggleButton", settings)
        self.assertIn("actionButtons", settings)
        self.assertNotIn("serviceActionButtons", components)
        self.assertNotIn("serviceActionButtons", settings)
        self.assertIn("runtime-controls", settings)
        self.assertIn("label: 'Load'", settings)
        self.assertIn("label: 'Unload'", settings)
        self.assertIn("ref.stage = String(", settings)
        self.assertIn("api.action(serviceId, action, extra)", settings)
        api_js = (ui_dir / "api.js").read_text(encoding="utf-8")
        self.assertIn("action: (service, action, extra = {})", api_js)
        self.assertNotIn("label: 'Start'", settings)
        self.assertNotIn("label: 'Stop'", settings)
        self.assertIn("listener-stop", settings)
        self.assertIn("listener-start", settings)
        self.assertIn(".runtime-toggle", styles)
        self.assertIn(".table-wrap select:disabled { color: var(--dim); opacity: .45;", styles)

    def test_top_left_controls_are_compact_buttons(self):
        html = (server.UI_DIR / "index.html").read_text(encoding="utf-8")
        css = (server.UI_DIR / "styles.css").read_text(encoding="utf-8")
        controls = html.split('<div class="topbar-controls">', 1)[1].split('<div class="topbar-actions">', 1)[0]
        for control in ("add-token", "remove-token", "memory-unit-toggle", "refresh-workbench"):
            self.assertIn(f'id="{control}"', controls)
        self.assertIn(">Controls<", controls)
        self.assertIn(">Add token<", controls)
        self.assertIn(">Remove token<", controls)
        self.assertIn(">Sliders<", controls)
        for slider in ("subusage-toggle", "model-settings-toggle", "memory-toggle"):
            self.assertIn(f'id="{slider}"', controls)
        self.assertIn(".topbar-controls { display: flex; align-items: flex-start; justify-content: flex-start;", css)
        self.assertIn("justify-content: flex-start", css.split(".topbar-control-row {", 1)[1].split("}", 1)[0])
        self.assertNotIn(".topbar-controls button", css)
        io_css = project_cfg.WORKBENCH_SHARED_CSS.read_text(encoding="utf-8")
        self.assertIn("min-height: var(--control-height);", io_css)

    def test_model_settings_opens_from_top_right_controls(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        controls = html.split('<div class="topbar-controls">', 1)[1].split('<div class="topbar-actions">', 1)[0]
        self.assertIn('id="model-settings-toggle"', controls)
        self.assertNotIn("tab-actions", html)
        self.assertNotIn("speech-settings-toggle", html)
        self.assertIn('id="model-settings-panel"', html)
        self.assertNotIn(">Model settings<", html)
        self.assertIn("header_sliders", settings)
        self.assertIn("route_key", settings)
        self.assertIn("'model-settings'", settings)
        labels = {row["id"]: row["label"] for row in ui_metadata.ui_metadata()["header_sliders"]}
        self.assertEqual(labels["model-settings"], "Model settings")

    def test_every_backend_view_and_test_route_has_a_renderer(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        tests = (ui_dir / "views" / "tests.js").read_text(encoding="utf-8")
        metadata = ui_metadata.ui_metadata()
        expected_renderers = {row.get("renderer", row["id"]) for row in metadata["views"]}
        renderer_block = app.split("const RENDERERS = {", 1)[1].split("};", 1)[0]
        renderers = set(re.findall(r"(\w+)\s*:", renderer_block))
        self.assertEqual(renderers, expected_renderers)
        for route_key in ("language-practice", "fullstacktest", "compare-tts"):
            self.assertIn(route_key, metadata["routes"])
        self.assertIn("renderFrame(container, viewId, label)", tests)
        self.assertIn("ui.routes[routeKey]", tests)

    def test_sub_usage_button_and_memory_unit_toggle_are_backend_driven(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        view = (ui_dir / "views" / "nonlocal.js").read_text(encoding="utf-8")
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertNotIn("subusage", views)
        self.assertIn("subusageView.render", settings)
        self.assertIn('id="subusage-toggle"', html)
        self.assertIn('id="subusage-panel"', html)
        self.assertNotIn('id="topbar-views"', html)
        self.assertIn("/api/sub-usage", api_script)
        self.assertIn("api.subUsage()", view)
        self.assertIn('id="memory-unit-toggle"', html)
        self.assertIn("api.setMemoryUnit", app)
        self.assertIn("ui.memory_unit", app)
        self.assertIn("/api/memory-unit", api_script)
        self.assertIn(ui_metadata.ui_metadata()["memory_unit"], ("GiB", "GB"))

    def test_model_settings_follow_the_plain_workbench_defaults(self):
        ui_dir = server.UI_DIR
        models = (ui_dir / "speech" / "practice-models.js").read_text(encoding="utf-8")
        status = (ui_dir / "speech" / "practice-status.js").read_text(encoding="utf-8")
        self.assertIn("if (pageView === 'settings')", models)
        self.assertIn("modelCatalog?.defaults?.workbench", models)
        self.assertIn("pageView === 'settings' || (pageView === 'practice' && hostedView)", models)
        self.assertIn("if (pageView !== 'settings') restoreModelChoices();", status)

    def test_evidence_uses_one_table_and_one_clickable_reader(self):
        ui_dir = server.UI_DIR
        view = (ui_dir / "views" / "evidence.js").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        components = (ui_dir / "components.js").read_text(encoding="utf-8")
        self.assertNotIn("evidence_filters", ui_metadata.ui_metadata())
        self.assertIn("const COLUMNS = ['Type', 'Area', 'Media', 'Path', 'Status', 'date']", view)
        self.assertIn("dateText(row.modified)", view)
        self.assertIn("column-filter-button", components)
        filter_rule = styles.split(".column-filter-button {", 1)[1].split("}", 1)[0]
        self.assertIn("position: absolute", filter_rule)
        self.assertIn("opacity: 0", filter_rule)
        self.assertIn("th:hover .column-filter-button", styles)
        self.assertIn("th.filter-inline .column-filter-button", styles)
        self.assertIn("syncFilterButtons", components)
        self.assertIn("filter-inline", components)
        self.assertIn("column-filter-menu", components)
        self.assertIn("COLUMN_ABBREVIATIONS", components)
        self.assertIn("export function columnLabel", components)
        self.assertIn("title: fullName", components)
        self.assertIn("Clear filters", components)
        self.assertIn("column-filter-range-slider", components)
        self.assertIn("type: 'range'", components)
        self.assertIn("rangeValueText", components)
        self.assertIn("numericColumnInfo", components)
        self.assertIn("select, input, textarea", components)
        self.assertIn("line-clamp: 2", styles)
        self.assertIn("row.media", view)
        self.assertIn("row.area", view)
        self.assertNotIn("mediaLabel", view)
        self.assertNotIn("shortPath", view)
        self.assertIn("api.runs", view)
        self.assertIn("api.logs", view)
        self.assertIn("api.logTail", view)
        self.assertIn("detail-head", view)
        self.assertIn("detail-pane", view)
        self.assertIn("evidence-path", view)
        self.assertIn("api.logs()", view)
        self.assertNotIn("runTable", view)
        self.assertNotIn("logs.render", view)
        self.assertNotIn("card('Runners'", view)
        self.assertFalse((ui_dir / "views" / "logs.js").exists())
        self.assertIn(".detail-head {", styles)
        self.assertIn(".list-detail {", styles)
        self.assertIn(".evidence-path {", styles)

    def test_data_tab_lists_memory_consumers(self):
        ui_dir = server.UI_DIR
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        view = (ui_dir / "views" / "memory.js").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertNotIn("memory", views)
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        self.assertIn('id="memory-toggle"', html)
        self.assertIn('id="memory-panel"', html)
        self.assertIn("memoryView.render", settings)
        self.assertIn("/api/memory-consumers", api_script)
        self.assertIn("fresh: true", api_script)
        self.assertIn("api.memoryUsage()", view)
        self.assertIn("text: 'Refresh'", view)
        self.assertIn("statGroup('VRAM'", view)
        self.assertIn("statGroup('RAM'", view)
        self.assertIn("const WORKBENCH_COLUMNS = ['Process', 'Role', 'PID', 'VRAM', 'RAM']", view)
        self.assertIn("groupProcesses", view)
        self.assertIn("scopeTotals(processes, 'Workbench')", view)
        self.assertIn("group.count > 1", view)
        self.assertIn("clipCell", view)
        self.assertIn("function clipCell(", (ui_dir / "components.js").read_text(encoding="utf-8"))
        self.assertIn("data-clip", (ui_dir / "components.js").read_text(encoding="utf-8"))
        self.assertIn("String(row.scope || 'Other')", view)
        self.assertIn("const EXTERNAL_COLUMNS = ['Process', 'PID', 'VRAM', 'RAM']", view)
        self.assertIn("String(row.pids[0])", view)
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".table-wrap .data-clip.open", styles)
        self.assertIn("defaultSort: { column: vramColumn, direction: 'desc' }", view)
        self.assertNotIn("'Scope'", view)
        self.assertIn("tableBody(workbenchRows, WORKBENCH_COLUMNS, true, 3)", view)
        self.assertIn("tableBody(externalRows, EXTERNAL_COLUMNS, false, 2)", view)
        self.assertIn("el('h3', { text: 'External' })", view)

    def test_harnesses_tab_lists_web_and_terminal_harnesses(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["harnesses"]["label"], "Harnesses")
        self.assertEqual(views["harnesses"]["group"], "main")
        self.assertNotIn("label: 'Harnesses'", app)
        self.assertIn("/api/harnesses", api_script)
        harness_script = (ui_dir / "views" / "harnesses.js").read_text(encoding="utf-8")
        self.assertIn("resourceRows", harness_script)
        self.assertIn("actionButtons", harness_script)
        self.assertIn("card(label, holder, message)", harness_script)
        self.assertNotIn("'Harnesses'", harness_script)
        self.assertNotIn("Phone address", harness_script)
        self.assertIn("Restart", harness_script)
        self.assertIn("disabled: !running", harness_script)
        self.assertIn("row.default_routes", harness_script)
        self.assertIn("localNetworkLinks", harness_script)
        self.assertIn("text: 'localhost'", harness_script)
        self.assertIn("text: 'LAN'", harness_script)
        self.assertTrue((ui_dir / "views" / "harnesses.js").is_file())

    def test_view_groups_keep_harnesses_control_and_static_pages(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        metadata = ui_metadata.ui_metadata()
        self.assertEqual([row["id"] for row in metadata["view_groups"]], ["main", "data", "tests"])
        self.assertEqual([row["label"] for row in metadata["view_groups"]], ["Control", "Data", "Static"])
        groups = {}
        for row in metadata["views"]:
            groups.setdefault(row["group"], []).append(row["id"])
        self.assertEqual(groups["main"], ["harnesses", "links"])
        self.assertEqual(metadata["default_view"], "links")
        self.assertEqual(groups["data"], ["docs", "evidence", "llmengines", "models", "review", "taxonomy"])
        views = {row["id"]: row for row in metadata["views"]}
        self.assertEqual(views["models"]["label"], "Models and framework test data")
        self.assertEqual(groups["tests"], ["compare-tts", "fullstacktest", "images", "language-practice"])
        self.assertIn('id="datatabs"', html)
        self.assertIn("getElementById('datatabs')", app)

    def test_harnesses_and_links_share_the_same_resource_table(self):
        ui_dir = server.UI_DIR
        components = (ui_dir / "components.js").read_text(encoding="utf-8")
        for name in ("harnesses.js", "links.js"):
            source = (ui_dir / "views" / name).read_text(encoding="utf-8")
            self.assertIn("resourceRows", source, name)
        self.assertIn("resourceTable", components)
        self.assertIn("RESOURCE_COLUMNS", components)
        self.assertIn("actionButtons", components)
        self.assertIn("toggleButton", components)
        self.assertIn("frameworkStatus", components)
        links = (ui_dir / "views" / "links.js").read_text(encoding="utf-8")
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        self.assertIn("toggleButton", links)
        self.assertIn("toggleButton", settings)
        self.assertIn("actionButtons", settings)

    def test_workbench_api_status_lives_on_the_workbench_listener_chip(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        self.assertNotIn('id="connection"', html)
        self.assertNotIn("API checking", html)
        self.assertNotIn("API connected", app)
        self.assertIn("Listeners unavailable", app)
        self.assertIn("status.workbench?.port", app)
        self.assertIn("lanStatus", app)
        self.assertIn("workbench.public_routes", app)
        self.assertIn("LAN off", app)

    def test_header_status_readouts_and_stage_rows_are_single_rows(self):
        html = (server.UI_DIR / "index.html").read_text(encoding="utf-8")
        actions = html.split('<div class="topbar-actions">', 1)[1].split("</header>", 1)[0]
        rows = actions.split('<div class="topbar-row">')[1:]
        self.assertEqual(len(rows), 3)
        self.assertNotIn('id="stage-readiness"', html)
        self.assertNotIn('id="service-listeners"', html)
        self.assertNotIn('id="stage-switches"', html)
        self.assertNotIn('id="services-ready"', html)
        self.assertIn('id="listener-count"', rows[0])
        self.assertIn('id="models-installed"', rows[0])
        self.assertIn('id="lan-status"', rows[0])
        self.assertIn(">Runtime<", rows[0])
        self.assertIn('id="gpu-memory"', rows[1])
        self.assertNotIn('id="refresh-workbench"', rows[1])
        self.assertIn('id="stage-rows"', actions)
        self.assertIn('id="eviction-order"', rows[2])
        self.assertIn('id="combination-select"', rows[2])
        css = (server.UI_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIn("flex-direction: column", css.split(".topbar-actions", 1)[1].split("}", 1)[0])

    def test_top_controls_align_left_and_panels_left(self):
        css = (server.UI_DIR / "styles.css").read_text(encoding="utf-8")
        shared = project_cfg.WORKBENCH_SHARED_CSS.read_text(encoding="utf-8")
        topbar = css.split(".topbar {", 1)[1].split("}", 1)[0]
        row = css.split(".topbar-row {", 1)[1].split("}", 1)[0]
        controls = css.split(".topbar-controls {", 1)[1].split("}", 1)[0]
        panel = shared.split("#settings-panel, #model-settings-panel, .slider-panel {", 1)[1].split("}", 1)[0]
        model_panel = css.split("\n#model-settings-panel, .slider-panel {", 1)[1].split("}", 1)[0]
        self.assertIn("flex-direction: column", topbar)
        self.assertIn("align-items: flex-start", topbar)
        self.assertIn("justify-content: flex-start", row)
        self.assertIn("justify-content: flex-start", controls)
        self.assertIn("justify-content: flex-start", css.split(".topbar-head {", 1)[1].split("}", 1)[0])
        self.assertIn("left: 0", panel)
        self.assertIn("border-right: 1px solid var(--line)", panel)
        self.assertIn("left: auto", model_panel)
        self.assertIn("right: 0", model_panel)
        self.assertIn("border-left: 1px solid var(--line)", model_panel)
        self.assertIn("animation: model-settings-slide-right", model_panel)
        self.assertIn("justify-content: flex-start", css.split(".table-toolbar {", 1)[1].split("}", 1)[0])

    def test_option_lists_are_alphabetical(self):
        ui_dir = server.UI_DIR
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        images = (ui_dir / "views" / "images.js").read_text(encoding="utf-8")
        self.assertIn("Object.keys(stages).sort", settings)
        self.assertIn("[...status.services].sort", app)
        self.assertIn("String(left).localeCompare(String(right)", images)
        self.assertTrue("Image to image" in images and "fileDataUrl" in images)

    def test_header_groups_and_composer_button_colors(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        shared = project_cfg.WORKBENCH_SHARED_CSS.read_text(encoding="utf-8")
        speech_css = (ui_dir / "speech" / "speech.css").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        self.assertIn(">Runtime<", html)
        self.assertIn('id="listener-count"', html)
        self.assertNotIn("Services ready", app)
        self.assertIn("Listeners ${activeListeners}/${listeners.length}", app)
        self.assertIn("not listening:", app)
        self.assertIn("Models installed ", app)
        self.assertNotIn(".runtime-state::before", styles)
        self.assertIn(
            '.runtime-state[data-state="active"], .runtime-state[data-state="active-proxy"], '
            '.runtime-state[data-state="loaded"] { color: var(--ok); }',
            styles,
        )
        self.assertIn('.runtime-state[data-state="loading"] { color: var(--warn); }', styles)
        self.assertIn("--table-cell-y:", shared)
        self.assertIn("--table-cell-x:", shared)
        self.assertIn("padding: var(--table-cell-y) var(--table-cell-x);", styles)
        self.assertNotIn("border-radius: 99px;", styles)
        self.assertIn("--table-valign: middle;", shared)
        self.assertIn("--table-font-size:", shared)
        self.assertIn("--table-line-height:", shared)
        self.assertIn("vertical-align: var(--table-valign);", styles)
        self.assertNotIn(".stage-row", styles)
        self.assertNotIn(".stage-rows", styles)
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        self.assertIn("showFramework ? row.framework || row.runtime || '' : ''", settings)
        self.assertIn("framework ? `${row.label} (${framework})` : row.label", settings)
        self.assertIn("--stop-bg:", shared)
        icon_button = shared.split(".icon-button {", 1)[1].split("}", 1)[0]
        self.assertIn("background: var(--on-bg);", icon_button)
        self.assertIn("border-color: var(--on-border);", icon_button)
        self.assertIn("#stop,#comparison-stop { background:var(--stop-bg);", speech_css)
        self.assertIn("#record,#record[aria-pressed=true] { background:var(--accent-bg);", speech_css)

    def test_header_marks_all_service_listeners_with_ports(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        settings = (ui_dir / "settings.js").read_text(encoding="utf-8")
        self.assertIn('id="stage-rows"', html)
        self.assertIn("getElementById('stage-rows')", settings)
        self.assertIn("getElementById('listener-count')", app)
        self.assertIn("runtime-framework", settings)
        self.assertIn("runtime-state", settings)
        self.assertIn("status.workbench?.port", app)
        self.assertIn("service.port", settings)
        self.assertIn("service?.loaded", settings)
        self.assertIn("service?.framework_loaded", settings)

    def test_stage_row_combines_controls_framework_and_model_status(self):
        settings = (server.UI_DIR / "settings.js").read_text(encoding="utf-8")
        self.assertIn("STAGE_COLUMNS", settings)
        for label in ("Purpose", "Model", "Mode", "Framework", "Listener", "Load", "Unload"):
            self.assertIn(f"'{label}'", settings)
        self.assertNotIn("'LAN'", settings)
        self.assertNotIn("'Proxy'", settings)
        self.assertNotIn("'Direct'", settings)
        self.assertIn("framework_options", settings)
        self.assertIn("data-framework-options", settings)
        self.assertNotIn("Framework options", settings)
        self.assertNotIn("Framework loaded", settings)
        self.assertNotIn("Model state", settings)
        self.assertNotIn("['framework_loaded',", settings)
        self.assertNotIn("['model_state',", settings)
        self.assertIn(
            "STAGE_DEFAULT_SORT = { column: STAGE_COLUMNS.findIndex(([key]) => key === 'framework'), "
            "direction: 'asc' }",
            settings,
        )
        self.assertIn("function stageRowCells", settings)
        self.assertIn("runtimeTable = table(", settings)
        self.assertIn("refreshTable(runtimeTable)", settings)
        self.assertNotIn("class: 'stage-row'", settings)
        self.assertNotIn("alignStageColumns", settings)
        self.assertIn("stageModelSelects.push(model)", settings)
        self.assertIn("stageSelects.push(mode)", settings)
        self.assertNotIn("modes.filter((item) => item.id === modeId)", settings)
        self.assertIn("...modes.map((item) => el('option', { value: item.id, text: item.title }))", settings)
        self.assertIn("listener-stop", settings)
        self.assertIn("function fillRuntime", settings)
        self.assertIn("selectedCatalogRow", settings)
        self.assertIn("coding-mode", settings)
        self.assertIn("disabled: choices.length > 1 ? null : ''", settings)
        self.assertIn("select.disabled = busy() || rows.length <= 1;", settings)
        self.assertIn("function listenerRuntime", settings)
        self.assertIn("frameworkLoaded", settings)
        self.assertIn("multilingualEntries", settings)
        self.assertIn("row.mode", settings)
        self.assertIn("service?.loaded", settings)
        self.assertIn("syncStatus", settings)
        self.assertIn("coding-model", settings)
        self.assertIn("row.models", settings)
        self.assertIn("Dense coding LLM", ui_metadata.ui_metadata()["coding"][0]["title"])
        self.assertIn("MoE coding LLM", ui_metadata.ui_metadata()["coding"][1]["title"])
        self.assertNotIn("workbenchRuntime", settings)
        self.assertNotIn("id: 'workbench'", settings)

    def test_service_model_and_workbench_summary_are_global_header_readouts(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        for name in ("listener-count", "models-installed", "workbench-platform"):
            self.assertIn(f'id="{name}"', html)
            self.assertIn(f"getElementById('{name}')", app)
        self.assertNotIn('id="services-ready"', html)
        self.assertNotIn("Services ready", app)
        self.assertIn("status.services", app)
        self.assertIn("status.models", app)
        self.assertIn("status.workbench", app)

    def test_static_views_use_a_title_only_header_and_option_rows(self):
        ui_dir = server.UI_DIR
        tests = (ui_dir / "views" / "tests.js").read_text(encoding="utf-8")
        images = (ui_dir / "views" / "images.js").read_text(encoding="utf-8")
        speech = (ui_dir / "speech" / "speech.html").read_text(encoding="utf-8")
        speech_css = (ui_dir / "speech" / "speech.css").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        shared = project_cfg.WORKBENCH_SHARED_CSS.read_text(encoding="utf-8")
        index = (ui_dir / "index.html").read_text(encoding="utf-8")
        self.assertIn("card(label, holder)", tests)
        self.assertIn("frame(holder,", tests)
        self.assertIn(".card:has(.frame-wrap) { width: 100%; }", styles)
        comparison = (ui_dir / "speech" / "audiocpp_comparison.js").read_text(encoding="utf-8")
        self.assertNotIn("document.getElementById('model')", comparison)
        self.assertIn("document.getElementById('tts-model')?.value", comparison)
        self.assertIn("card(label, modeRow, generateBrowser)", images)
        self.assertNotIn("'Images'", images)
        self.assertNotIn("'Output images'", images)
        self.assertIn("image-compare-columns", images)
        self.assertIn("All image models", images)
        self.assertIn("api.generateImage(", images)
        self.assertNotIn('id="comparison-mode"', speech)
        self.assertNotIn("comparison-image-choices", speech)
        self.assertNotIn("image-comparison.js", speech)
        self.assertNotIn("comparison-pickers.js", speech)
        self.assertNotIn("comparison-picker-toggle", speech)
        self.assertIn('<select id="comparison-voices" multiple size="4"', speech)
        head = speech.split('<header class="page-head">', 1)[1].split("</header>", 1)[0]
        self.assertIn('id="workspace-title"', head)
        self.assertNotIn("stage-toggles", head)
        self.assertNotIn("language-pickers", head)
        self.assertNotIn("multilingual-pickers", head)
        self.assertEqual(speech.count('class="option-row'), 3)
        composer = speech.split('<div class="chat-composer">', 1)[1].split('<section id="conversation-history"', 1)[0]
        self.assertIn('id="language-settings"', composer)
        self.assertLess(composer.index('id="box"'), composer.index('id="language-settings"'))
        self.assertLess(composer.index('<form id="form">'), composer.index('id="language-settings"'))
        comparison = speech.split('<div class="comparison-input">', 1)[1]
        comparison = comparison.split('<section id="comparison-results"', 1)[0]
        self.assertLess(comparison.index("comparison-composer"), comparison.index("comparison-load"))
        self.assertLess(comparison.index("comparison-text"), comparison.index("comparison-choices"))
        self.assertIn("el('div', { class: 'output-left' }, promptField, generateForm, pickerRow)", images)
        self.assertLess(images.index("const promptField"), images.index("const generateForm"))
        self.assertIn(".option-row { display:flex; align-items:flex-end;", speech_css)
        self.assertIn("html[data-hosted=true] .page-head", speech_css)
        self.assertIn("html[data-hosted=true] .workspace", speech_css)
        self.assertIn("html[data-hosted=true] .chat { width:100%; margin:0; }", speech_css)
        self.assertIn("html[data-hosted=true] body { background:transparent; }", speech_css)
        self.assertIn(".comparison-input {", speech_css)
        self.assertNotIn("comparison-prompt", speech)
        self.assertNotIn("Text to compare</label>", speech)
        self.assertNotIn("el('span', { text: 'Prompt' })", images)
        self.assertNotIn("field('Negative prompt'", images)
        self.assertIn("placeholder: 'Prompt'", images)
        self.assertIn("placeholder: 'Negative prompt'", images)
        self.assertIn(".gen-field > textarea, .gen-field > input, .gen-field > select {", styles)
        self.assertNotIn(".gen-field textarea", styles)
        self.assertIn("#measurements #clear-metrics { margin-top:12px; }", speech_css)
        self.assertIn('class="comparison-input"', speech)
        self.assertIn('<link rel="stylesheet" href="/shared/io.css">', speech)
        self.assertIn('<link rel="stylesheet" href="/shared/io.css">', index)
        self.assertIn('class="chat-layout io-columns"', speech)
        self.assertIn('class="io-columns"', speech)
        self.assertIn("'output-browser io-columns'", images)
        self.assertIn(".chat-layout { margin:14px 0; align-items:stretch; }", speech_css)
        self.assertIn(".chat-composer { display:contents; }", speech_css)
        self.assertIn(".chat-layout #form { grid-column:1; grid-row:1; margin:0; }", speech_css)
        self.assertIn(".chat-layout #conversation-history { grid-column:2; grid-row:1;", speech_css)
        self.assertIn("#conversation-history .conversation-head { margin-bottom:10px; }", speech_css)
        self.assertNotIn("conversation-title", speech)
        self.assertNotIn(">Conversation</h2>", speech)
        self.assertIn(".composer-shell {", shared)
        self.assertIn("min-height: var(--textarea-min-height);", shared)
        self.assertIn("--composer-height: 6.5rem;", shared)
        self.assertIn("height: var(--composer-height);", shared)
        self.assertIn("margin-top: auto;", shared)
        self.assertIn(".composer-shell textarea:focus { outline: none; }", shared)
        self.assertIn("height:var(--composer-height);", speech_css)
        self.assertIn(
            "html[data-view=comparison] #comparison-results { min-width:0; height:var(--composer-height);", speech_css
        )
        self.assertIn(
            ".output-right { display: flex; flex-direction: column; min-width: 0; min-height: 0; height: var(--composer-height); }",
            styles,
        )
        self.assertIn("grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);", shared)
        self.assertNotIn(".composer-shell {", speech_css)
        self.assertNotIn(".composer-shell {", styles)
        self.assertNotIn("grid-template-columns:minmax(0,1fr)", speech_css)
        output_browser = styles.split(".output-browser {", 1)[1].split("}", 1)[0]
        self.assertNotIn("grid-template-columns", output_browser)

    def test_file_paths_render_as_path_links(self):
        ui_dir = server.UI_DIR
        components = (ui_dir / "components.js").read_text(encoding="utf-8")
        evidence = (ui_dir / "views" / "evidence.js").read_text(encoding="utf-8")
        docs = (ui_dir / "views" / "docs.js").read_text(encoding="utf-8")
        models = (ui_dir / "views" / "models.js").read_text(encoding="utf-8")
        images = (ui_dir / "views" / "images.js").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        self.assertIn("export function pathLink", components)
        self.assertIn("text: 'path'", components)
        self.assertIn("pathLink(path", evidence)
        self.assertIn("pathLink(document.path", docs)
        self.assertIn("pathLink(file)", models)
        self.assertIn("pathLink(result.saved_path)", images)
        self.assertIn(".evidence-path { display: inline-block; }", styles)
        self.assertNotIn(".evidence-path { display: block; max-width: 20rem;", styles)

    def test_engines_tab_uses_backend_groups_and_shared_table(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        view = (ui_dir / "views" / "engines.js").read_text(encoding="utf-8")
        components = (ui_dir / "components.js").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["llmengines"]["label"], "LLM engines")
        self.assertEqual(views["llmengines"]["group"], "data")
        self.assertIn("llmengines: engines.render", app)
        self.assertIn("engines: () => getJson('/api/engines')", api_script)
        self.assertIn("api.engines()", view)
        self.assertIn("payload.groups", view)
        self.assertIn("row.group === group.id", view)
        self.assertIn("`${group.title} (${cells.length})`", view)
        self.assertIn("flag(row.installed)", view)
        self.assertIn("flag(row.moe_optimized)", view)
        self.assertIn("ENGINE_COLUMNS", view)
        self.assertIn("'targets'", view)
        self.assertIn("'evidence'", view)
        for abbreviation in ("['engine', 'eng']", "['targets', 'tgt']", "['evidence', 'ev']"):
            self.assertIn(abbreviation, components)

    def test_review_tab_shows_code_counts_by_type_and_section(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        view = (ui_dir / "views" / "review.js").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["review"]["label"], "Review")
        self.assertEqual(views["review"]["group"], "data")
        self.assertIn("review: review.render", app)
        self.assertIn("review: () => getJson('/api/review')", api_script)
        self.assertIn("api.review()", view)
        self.assertIn("By file type", view)
        self.assertIn("By section", view)
        self.assertIn("File count review", view)
        self.assertIn("AREA_COLUMNS", view)
        self.assertIn("totals.classes", view)
        self.assertIn("totals.functions", view)
        self.assertIn("totals.files", view)

    @fixture_processes()
    def test_workbench_browser_javascript_lints_clean(self):
        folder = server.UI_DIR.relative_to(project_cfg.BASE_DIR).as_posix()
        result = subprocess.run(
            [project_cfg.bun_executable(), "lint", "--quiet", folder],
            cwd=project_cfg.BASE_DIR,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class InactiveFrameworkTests(unittest.TestCase):
    def test_active_service_ids_follow_the_catalog_in_use_flag(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from scripts.download.frameworks import framework_catalog

        tools = [
            SimpleNamespace(name="koboldcpp", in_use=True),
            SimpleNamespace(name="comfyui/rocm", in_use=False),
            SimpleNamespace(name="speech/both/audiocpp/rocm", in_use=False),
        ]
        with patch.object(framework_catalog, "TOOLS", tools):
            self.assertEqual(framework_catalog.active_service_ids(), frozenset({"koboldcpp"}))

    def test_link_rows_carry_the_active_flag(self):
        from unittest.mock import patch

        from scripts.launchers.workbench import ui_links

        with patch.object(ui_links, "active_service_ids", return_value=frozenset({"koboldcpp"})):
            rows = ui_links.ui_links()
        every = [row for group in rows.values() for row in group]
        self.assertTrue(all(isinstance(row["active"], bool) for row in every))
        by_id = {row["id"]: row for row in every}
        self.assertTrue(by_id["kobold_lite"]["active"])
        self.assertFalse(by_id["llama_ui"]["active"])

    def test_harness_payload_lists_inactive_harnesses_without_actions(self):
        from unittest.mock import patch

        from scripts.launchers.workbench import harness_defs, harnesses

        inactive = harness_defs.HarnessWeb("demo", "Demo", 5199, None, "Demo harness")
        with (
            patch.object(harnesses, "WEB_HARNESSES", ()),
            patch.object(harnesses, "NO_WEB_HARNESSES", ()),
            patch.object(harnesses, "INACTIVE_WEB_HARNESSES", (inactive,)),
            patch.object(harnesses, "INACTIVE_NO_WEB_HARNESSES", ()),
        ):
            payload = harnesses.payload("127.0.0.1", 5099, "token", "127.0.0.1")
        rows = payload["harnesses"]
        self.assertEqual([row["id"] for row in rows], ["demo"])
        self.assertFalse(rows[0]["active"])
        self.assertEqual(rows[0]["actions"], [])


if __name__ == "__main__":
    unittest.main()
