"""Workbench shell contracts: header controls and view tabs."""

import subprocess
import unittest

from src.config import launcher_profiles as profile_cfg
from src.config import project_config as project_cfg
from src.launchers.workbench import server, ui_metadata
from src.launchers.workbench.harness import harnesses
from src.tests.shared.model_free import fixture_processes


class WorkbenchUiTests(unittest.TestCase):
    def test_workbench_header_renders_stages_from_backend_metadata(self):
        html = (server.UI_DIR / "index.html").read_text(encoding="utf-8")
        script = "\n".join(
            (server.UI_DIR / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        script = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        script = "\n".join(
            (server.UI_DIR / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        self.assertIn("memoryValue", app)
        self.assertIn("`${name} ${usedText} / ${bytes(total)}${freeText}`", app)
        self.assertNotIn("used${free", app)

    def test_tables_name_their_default_order_and_current_sort(self):
        ui_dir = server.UI_DIR
        components = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("components.js", "table.js")
        )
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
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        from src.config import launcher_speech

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
        components = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("components.js", "table.js")
        )
        self.assertIn("MEASUREMENT_COLUMNS", models)
        self.assertIn("  'date',\n  'path',\n];", models)
        self.assertIn("sortCell(pathLink(row.source), row.source || '')", models)
        self.assertNotIn("['source', 'src']", components)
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
        self.assertEqual(views["testfullstack"]["label"], "Test: Full stack")
        self.assertEqual(views["testfullstack"]["group"], "tests")
        self.assertNotIn("label: 'Test: Full stack'", app)
        self.assertNotIn("speechtest", app)

    def test_views_and_speech_pages_report_display_time(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        speech = (ui_dir / "speech" / "speech.html").read_text(encoding="utf-8")
        tests_view = (ui_dir / "views" / "tests.js").read_text(encoding="utf-8")
        practice_models = (ui_dir / "speech" / "practice-models.js").read_text(encoding="utf-8")
        practice_status = (ui_dir / "speech" / "practice-status.js").read_text(encoding="utf-8")
        self.assertIn('id="view-display-time"', html)
        self.assertIn("Displayed ${elapsed} ms", app)
        self.assertIn("firstRender ? 0 : performance.now()", app)
        self.assertIn("dataset.viewDisplayMs", app)
        self.assertIn("if (live) view.replaceChildren(holder);", app)
        self.assertIn('id="workspace-display-time"', speech)
        self.assertIn('src="/shared/browser/speech_tools.js"', speech)
        self.assertNotIn("../shared/browser/", speech)
        self.assertIn("if (!document) return;", tests_view)
        self.assertIn("speech-display-ready", speech)
        self.assertIn("speech-display-ready", tests_view)
        self.assertIn("markDisplayReady", practice_models)
        self.assertIn("markDisplayReady", practice_status)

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
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        settings = "\n".join(
            (server.UI_DIR / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        self.assertIn("LLM: Dense coding", ui_metadata.ui_metadata()["coding"][0]["title"])
        self.assertIn("LLM: MoE coding", ui_metadata.ui_metadata()["coding"][1]["title"])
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
        self.assertIn("api.mountData()", app)
        self.assertIn("updateDataMount(status.data_mount)", app)
        self.assertIn(
            "mountData: () => postJson('/api/mount-data', {})", (ui_dir / "api.js").read_text(encoding="utf-8")
        )

    def test_static_views_use_a_title_only_header_and_option_rows(self):
        ui_dir = server.UI_DIR
        tests = (ui_dir / "views" / "tests.js").read_text(encoding="utf-8")
        images = (ui_dir / "views" / "images.js").read_text(encoding="utf-8")
        speech = (ui_dir / "speech" / "speech.html").read_text(encoding="utf-8")
        speech_css = (ui_dir / "speech" / "speech.css").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        shared = project_cfg.WORKBENCH_SHARED_CSS.read_text(encoding="utf-8")
        index = (ui_dir / "index.html").read_text(encoding="utf-8")
        self.assertIn('<label>TTS: Start<select id="speech-start">', speech)
        self.assertIn('<label class="test-only direct-tts-only">TTS: Streaming<select id="mode">', speech)
        self.assertIn('<option value="sentence">Streaming</option>', speech)
        self.assertIn('<option value="full_reply">Not streaming</option>', speech)
        self.assertIn('<option value="stream">Streaming</option>', speech)
        self.assertIn('<option value="buffered">Not streaming</option>', speech)
        self.assertNotIn("As sentences arrive", speech)
        self.assertNotIn("Speech start", speech)
        self.assertNotIn("Direct TTS delivery", speech)
        self.assertEqual(
            speech.count("for (const id of ['buffer', 'rate', 'transport', ...Object.keys(generationFields)])"), 2
        )
        self.assertEqual(speech.count("if (!config.practice_gateway) document.getElementById('voice').value = '';"), 2)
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
        self.assertIn("const OUTPUT_ROWS = 4;", images)
        self.assertIn("grid.style.maxHeight =", images)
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
        self.assertIn(".chat-layout { margin:14px 0; align-items:start; }", speech_css)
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
        self.assertNotRegex(speech_css, r"(?<!min-)height:var\(--composer-height\);")
        self.assertIn(
            "html[data-view=comparison] #comparison-results { min-width:0; height:auto; "
            "min-height:var(--composer-height);",
            speech_css,
        )
        self.assertIn(
            ".chat-layout #conversation-history { grid-column:2; grid-row:1; display:flex; "
            "flex-direction:column; min-width:0; height:auto; min-height:var(--composer-height);",
            speech_css,
        )
        self.assertIn(
            ".output-right { display: flex; flex-direction: column; min-width: 0; height: auto; "
            "min-height: var(--composer-height); }",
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
        components = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("components.js", "table.js")
        )
        evidence = (ui_dir / "views" / "evidence.js").read_text(encoding="utf-8")
        docs = (ui_dir / "views" / "docs.js").read_text(encoding="utf-8")
        models = (ui_dir / "views" / "models.js").read_text(encoding="utf-8")
        images = (ui_dir / "views" / "images.js").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        self.assertIn("export function pathLink", components)
        self.assertIn("text: 'path'", components)
        self.assertIn("text: 'link'", components)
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
        components = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("components.js", "table.js")
        )
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["enginesllm"]["label"], "Engines: LLM")
        self.assertEqual(views["enginesllm"]["group"], "data")
        self.assertIn("llmengines: engines.render", app)
        self.assertIn("engines: () => getJson('/api/engines')", api_script)
        self.assertIn("api.engines()", view)
        self.assertIn("engineGroupedView", view)
        self.assertIn("payload.groups", components)
        self.assertIn("row.group === group.id", components)
        self.assertIn("`${group.title} (${cells.length})`", components)
        self.assertIn("flag(row.installed)", view)
        self.assertIn("flag(row.moe_optimized)", view)
        self.assertIn("ENGINE_COLUMNS", view)
        self.assertIn("'stars'", view)
        self.assertIn("'targets'", view)
        self.assertIn("'evidence'", view)
        other_view = (ui_dir / "views" / "other_engines.js").read_text(encoding="utf-8")
        self.assertEqual(views["enginesother"]["label"], "Engines: Other")
        self.assertEqual(views["enginesother"]["group"], "data")
        self.assertIn("otherengines: otherEngines.render", app)
        self.assertIn("otherEngines: () => getJson('/api/other-engines')", api_script)
        self.assertIn("api.otherEngines()", other_view)
        self.assertIn("OTHER_ENGINE_COLUMNS", other_view)
        self.assertIn("'repo'", other_view)
        for abbreviation in ("['engine', 'eng']", "['targets', 'tgt']", "['evidence', 'ev']"):
            self.assertIn(abbreviation, components)

    def test_review_tab_shows_code_counts_by_type_and_section(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        view = (ui_dir / "views" / "review.js").read_text(encoding="utf-8")
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["review"]["label"], "Review")
        self.assertEqual(views["review"]["group"], "reference")
        self.assertIn("review: review.render", app)
        self.assertIn("review: () => getJson('/api/review')", api_script)
        self.assertIn("api.review()", view)
        self.assertIn("Review: File types", view)
        self.assertIn("Review: Sections", view)
        self.assertIn("Review: File counts", view)
        self.assertIn("AREA_COLUMNS", view)
        self.assertIn("class: 'review-columns'", view)
        self.assertIn(".review-columns { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));", styles)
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
    def test_resource_rows_combine_all_rows_when_nothing_is_running(self):
        ui_dir = server.UI_DIR
        components = (ui_dir / "components.js").read_text(encoding="utf-8")
        links = (ui_dir / "views" / "links.js").read_text(encoding="utf-8")
        harnesses_view = (ui_dir / "views" / "harnesses.js").read_text(encoding="utf-8")
        self.assertIn("!entries.some((entry) => entry.running)", components)
        self.assertIn("running: status.active", links)
        self.assertIn("running: Boolean(running)", harnesses_view)

    def test_active_service_ids_follow_the_catalog_in_use_flag(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from src.download.frameworks import framework_catalog

        tools = [
            SimpleNamespace(name="koboldcpp", in_use=True),
            SimpleNamespace(name="comfyui/rocm", in_use=False),
            SimpleNamespace(name="speech/both/audiocpp/rocm", in_use=False),
        ]
        with patch.object(framework_catalog, "TOOLS", tools):
            self.assertEqual(framework_catalog.active_service_ids(), frozenset({"koboldcpp"}))

    def test_link_rows_carry_the_active_flag(self):
        from unittest.mock import patch

        from src.launchers.workbench import ui_links

        with patch.object(ui_links, "active_service_ids", return_value=frozenset({"koboldcpp"})):
            rows = ui_links.ui_links()
        every = [row for group in rows.values() for row in group]
        self.assertTrue(all(isinstance(row["active"], bool) for row in every))
        by_id = {row["id"]: row for row in every}
        self.assertTrue(by_id["kobold_lite"]["active"])
        self.assertFalse(by_id["uillama"]["active"])

    def test_harness_payload_lists_inactive_harnesses_without_actions(self):
        from unittest.mock import patch

        from src.launchers.workbench.harness import harness_defs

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
