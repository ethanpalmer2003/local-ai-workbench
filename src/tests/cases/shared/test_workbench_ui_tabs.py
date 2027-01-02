"""Workbench tabs, taxonomy, links and control layout tests."""

import re
import unittest
from typing import Any, cast

from src.config import project_config as project_cfg
from src.launchers.workbench import server, ui_metadata
from src.launchers.workbench.harness import harnesses


class WorkbenchUiTabsTests(unittest.TestCase):
    def test_taxonomy_tab_reads_the_taxonomy_payload(self):
        from src.config.shared import framework_taxonomy as taxonomy
        from src.download.frameworks import framework_catalog
        from src.launchers.workbench.views import taxonomy_view

        views = {row["id"]: row for row in ui_metadata.ui_metadata()["views"]}
        self.assertEqual(views["taxonomy"]["label"], "Taxonomy")
        self.assertEqual(views["taxonomy"]["group"], "reference")
        payload = cast(dict[str, Any], taxonomy_view.payload())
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
        self.assertEqual(framework_leaves["llm"]["title"], "Engines: LLM inference")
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
        taxonomy_js = (server.UI_DIR / "views/taxonomy.js").read_text(encoding="utf-8")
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
        self.assertEqual(views["docs"]["group"], "reference")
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
        self.assertEqual(bound["public_routes"], ["/practice/language/"])
        self.assertFalse(loopback["lan_bound"])
        self.assertEqual(loopback["lan_url"], "")
        self.assertEqual(loopback["public_routes"], [])

    def test_framework_status_uses_active_and_inactive_only(self):
        components = "\n".join(
            (server.UI_DIR / source).read_text(encoding="utf-8") for source in ("components.js", "table.js")
        )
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
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        self.assertIn("text: 'link'", links)
        self.assertIn("linkAnchor(lan)", links)
        self.assertIn("linkAnchor(proxy)", links)
        self.assertIn("linkAnchor(direct)", links)
        self.assertIn("frameworkStatus(service, state)", links)
        self.assertIn("toggleButton(status.text", links)
        self.assertNotIn("serviceActionButtons", links)
        self.assertIn("resourceRows(holder, entries, LINK_COLUMNS)", links)
        workbench_rows = {row["id"] for row in ui_metadata.ui_metadata()["links"]["workbench"]}
        self.assertEqual(workbench_rows, {"uillama", "kobold_lite"})
        self.assertNotIn("settingsmodel", workbench_rows)
        self.assertNotIn("practicelanguage", workbench_rows)
        self.assertNotIn("testfullstack", workbench_rows)
        self.assertNotIn("ttscompare", workbench_rows)

    def test_link_only_pages_are_on_the_links_tab_not_the_test_tabs(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        tests = (ui_dir / "views" / "tests.js").read_text(encoding="utf-8")
        for view_id, label in (
            ("practicepage", "Language practice page"),
            ("uillama", "UI: Llama"),
            ("openwebui", "Open WebUI"),
            ("koboldlite", "Kobold Lite"),
        ):
            self.assertNotIn(f"id: '{view_id}'", app)
            self.assertNotIn(label, app)
        self.assertNotIn("renderLink", tests)
        links_api = (ui_dir.parent / "ui_links.py").read_text(encoding="utf-8")
        self.assertIn("uillama", links_api)
        self.assertIn("kobold_lite", links_api)
        self.assertIn("openwebui", links_api)

    def test_services_controls_live_in_the_runtime_table(self):
        ui_dir = server.UI_DIR
        components = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("components.js", "table.js")
        )
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
        controls = html.split('<div class="topbar-controls">', 1)[1].split('<div class="topbar-actions">', 1)[0]
        self.assertIn('id="model-settings-toggle"', controls)
        self.assertNotIn("tab-actions", html)
        self.assertNotIn("speech-settings-toggle", html)
        self.assertIn('id="model-settings-panel"', html)
        self.assertNotIn(">Settings: Model<", html)
        self.assertIn("header_sliders", settings)
        self.assertIn("route_key", settings)
        self.assertIn("'model-settings'", settings)
        labels = {row["id"]: row["label"] for row in ui_metadata.ui_metadata()["header_sliders"]}
        self.assertEqual(labels["model-settings"], "Settings: Model")

    def test_every_backend_view_and_test_route_has_a_renderer(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        tests = (ui_dir / "views" / "tests.js").read_text(encoding="utf-8")
        metadata = ui_metadata.ui_metadata()
        expected_renderers = {row.get("renderer", row["id"]) for row in metadata["views"]}
        renderer_block = app.split("const RENDERERS = {", 1)[1].split("};", 1)[0]
        renderers = set(re.findall(r"(\w+)\s*:", renderer_block))
        self.assertEqual(renderers, expected_renderers)
        for route_key in ("practicelanguage", "testfullstack", "ttscompare"):
            self.assertIn(route_key, metadata["routes"])
        self.assertIn("renderFrame(container, viewId, label)", tests)
        self.assertIn("ui.routes[routeKey]", tests)

    def test_sub_usage_button_and_memory_unit_toggle_are_backend_driven(self):
        ui_dir = server.UI_DIR
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        api_script = (ui_dir / "api.js").read_text(encoding="utf-8")
        view = (ui_dir / "views" / "nonlocal.js").read_text(encoding="utf-8")
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        components = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("components.js", "table.js")
        )
        self.assertNotIn("evidence_filters", ui_metadata.ui_metadata())
        self.assertIn("const COLUMNS = ['Type', 'Area', 'Path', 'Status', 'date']", view)
        self.assertIn("dateText(row.modified)", view)
        self.assertIn("{ defaultSort: { column: 4, direction: 'desc' } }", view)
        self.assertIn("column-filter-button", components)
        filter_rule = styles.split(".column-filter-button {", 1)[1].split("}", 1)[0]
        self.assertNotIn("position: absolute", filter_rule)
        self.assertNotIn("opacity: 0", filter_rule)
        self.assertNotIn("th.filter-inline .column-filter-button", styles)
        self.assertNotIn("syncFilterButtons", components)
        self.assertNotIn("filter-inline", components)
        self.assertIn("column-filter-menu", components)
        self.assertIn("COLUMN_ABBREVIATIONS", components)
        self.assertIn("export function columnLabel", components)
        self.assertIn("title: fullName", components)
        self.assertIn("Clear filters", components)
        self.assertNotIn("column-filter-range-slider", components)
        self.assertNotIn("type: 'range'", components)
        self.assertNotIn("rangeValueText", components)
        self.assertIn("function numericColumn", components)
        self.assertIn("!numericColumn(entries, column)", components)
        self.assertIn("select, input, textarea", components)
        self.assertIn("line-clamp: 2", styles)
        self.assertNotIn("Media", view)
        self.assertNotIn("row.media", view)
        self.assertIn("function statusView", view)
        self.assertIn("'Information'", view)
        self.assertIn("'Success'", view)
        self.assertIn("'Failure'", view)
        self.assertIn("badge(row.status, row.statusTone)", view)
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
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
        self.assertIn('id="memory-toggle"', html)
        self.assertIn('id="memory-panel"', html)
        self.assertIn("memoryView.render", settings)
        self.assertIn("/api/memory-consumers", api_script)
        self.assertIn("fresh: true", api_script)
        self.assertIn("api.memoryUsage()", view)
        self.assertIn("text: 'Refresh'", view)
        self.assertIn("statGroup('VRAM'", view)
        self.assertIn("statGroup('RAM'", view)
        self.assertIn("statGroup('iGPU'", view)
        self.assertIn("payload.igpu", view)
        self.assertIn("const WORKBENCH_COLUMNS = ['Process', 'Role', 'PID', 'VRAM', 'RAM']", view)
        self.assertIn("groupProcesses", view)
        self.assertIn("Memory unit: ${memoryUnitLabel()}", view)
        self.assertNotIn("bytes(", view)
        self.assertIn("scopeTotals(processes, 'Workbench')", view)
        self.assertIn("group.count > 1", view)
        self.assertIn("clipCell", view)
        self.assertIn(
            "function clipCell(",
            ("\n".join((ui_dir / source).read_text(encoding="utf-8") for source in ("components.js", "table.js"))),
        )
        self.assertIn(
            "data-clip",
            ("\n".join((ui_dir / source).read_text(encoding="utf-8") for source in ("components.js", "table.js"))),
        )
        self.assertIn("String(row.scope || 'Other')", view)
        self.assertIn("const EXTERNAL_COLUMNS = ['Process', 'PID', 'VRAM', 'RAM']", view)
        self.assertIn("String(row.pids[0])", view)
        styles = (ui_dir / "styles.css").read_text(encoding="utf-8")
        self.assertIn("#memory-panel .card { width: 100%; }", styles)
        self.assertIn("#memory-panel .table-wrap { width: 100%; }", styles)
        self.assertIn("grid-template-columns: repeat(auto-fit, minmax(200px, 1fr))", styles)
        self.assertIn("justify-content: space-between", styles.split(".memory-head", 1)[1].split("}", 1)[0])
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
        self.assertIn("disabled: action === 'restart' && !running", harness_script)
        self.assertIn("const ACTION_ORDER = ['start-local', 'start-nonlocal', 'stop', 'restart']", harness_script)
        self.assertIn("resourceRows(holder, entries, HARNESS_COLUMNS)", harness_script)
        self.assertIn("...ACTION_ORDER.map(actionCell)", harness_script)
        self.assertIn("row.default_routes", harness_script)
        self.assertIn("localNetworkLinks", harness_script)
        self.assertEqual(harness_script.count("text: 'link'"), 2)
        self.assertTrue((ui_dir / "views" / "harnesses.js").is_file())

    def test_view_groups_keep_harnesses_control_and_ui_pages(self):
        ui_dir = server.UI_DIR
        html = (ui_dir / "index.html").read_text(encoding="utf-8")
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        metadata = ui_metadata.ui_metadata()
        self.assertEqual(
            [row["id"] for row in metadata["view_groups"]], ["main", "data", "reference", "review", "tests"]
        )
        self.assertEqual(
            [row["label"] for row in metadata["view_groups"]], ["Control", "Data", "Reference", "Review", "UI"]
        )
        groups = {}
        for row in metadata["views"]:
            groups.setdefault(row["group"], []).append(row["id"])
        self.assertEqual(groups["main"], ["harnesses", "links"])
        self.assertEqual(metadata["default_view"], "links")
        self.assertEqual(groups["data"], ["datamodels", "enginesllm", "enginesother", "evidence"])
        self.assertEqual(groups["reference"], ["docs", "taxonomy"])
        self.assertEqual(groups["review"], ["review"])
        views = {row["id"]: row for row in metadata["views"]}
        self.assertEqual(views["datamodels"]["label"], "Data: Models and framework tests")
        self.assertEqual(groups["tests"], ["images", "practicelanguage", "testfullstack", "ttscompare"])
        self.assertIn('id="datatabs"', html)
        self.assertIn('id="referencetabs"', html)
        self.assertIn('id="reviewtabs"', html)
        self.assertIn("getElementById('datatabs')", app)
        self.assertIn("getElementById('referencetabs')", app)
        self.assertIn("getElementById('reviewtabs')", app)

    def test_harnesses_and_links_share_the_same_resource_table(self):
        ui_dir = server.UI_DIR
        components = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("components.js", "table.js")
        )
        for name in ("harnesses.js", "links.js"):
            source = (ui_dir / "views" / name).read_text(encoding="utf-8")
            self.assertIn("resourceRows", source, name)
        self.assertIn("resourceTable", components)
        self.assertIn("RESOURCE_COLUMNS", components)
        self.assertIn("actionButtons", components)
        self.assertIn("toggleButton", components)
        self.assertIn("frameworkStatus", components)
        links = (ui_dir / "views" / "links.js").read_text(encoding="utf-8")
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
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
        self.assertEqual(len(rows), 4)
        self.assertNotIn('id="stage-readiness"', html)
        self.assertNotIn('id="service-listeners"', html)
        self.assertNotIn('id="stage-switches"', html)
        self.assertNotIn('id="services-ready"', html)
        self.assertIn('id="listener-count"', rows[0])
        self.assertIn('id="models-installed"', rows[0])
        self.assertIn('id="workbench-platform"', rows[0])
        self.assertIn(">Runtime<", rows[0])
        self.assertNotIn('id="lan-status"', rows[0])
        self.assertIn('id="view-display-time"', rows[1])
        self.assertIn('id="lan-status"', rows[1])
        self.assertIn('id="data-mount"', rows[1])
        self.assertIn('id="mount-data"', rows[1])
        self.assertIn('id="gpu-memory"', rows[2])
        self.assertIn('id="ram-memory"', rows[2])
        self.assertNotIn('id="refresh-workbench"', rows[2])
        self.assertIn('id="stage-rows"', actions)
        self.assertIn('id="eviction-order"', rows[3])
        self.assertIn('id="combination-select"', rows[3])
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
        settings = "\n".join(
            (ui_dir / source).read_text(encoding="utf-8") for source in ("settings.js", "settings_panels.js")
        )
        app = (ui_dir / "app.js").read_text(encoding="utf-8")
        images = (ui_dir / "views" / "images.js").read_text(encoding="utf-8")
        self.assertIn("Object.keys(stages).sort", settings)
        self.assertIn("[...status.services].sort", app)
        self.assertIn("String(left).localeCompare(String(right)", images)
        self.assertTrue("Image to image" in images and "fileDataUrl" in images)
