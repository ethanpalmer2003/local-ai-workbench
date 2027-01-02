"""Workbench source checks for workspace, usage, review and display screens."""

import re
from pathlib import Path

from src.config import project_config as project_cfg
from src.config.models import api as model_cfg
from src.config.shared import framework_taxonomy, speech_views
from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from src.download.frameworks.framework_catalog import active_harness_ids
from src.launchers import coding_local
from src.launchers.workbench import speech_assets, ui_links, ui_metadata
from src.launchers.workbench.harness import harness_defs
from src.launchers.workbench.views import engine_view, evidence_view, models_view, taxonomy_view
from src.review.checks.workbench import ui_contract
from src.review.checks.workbench.frontend_core import WORKBENCH_UI, read
from src.shared.file_sets import maintained_files

BROAD_TERMS = frozenset(
    {
        "amd",
        "asr",
        "data",
        "defaults",
        "engines",
        "image",
        "interfaces",
        "llm",
        "models",
        "practice",
        "review",
        "settings",
        "targets",
        "test",
        "tools",
        "tts",
        "ui",
        "usage",
        "video",
    }
)
WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")
LEGACY_LINK_PATTERNS = (
    re.compile(r"\b(?:OLD|LEGACY|DEPRECATED|PREVIOUS)_(?:LINKS?|ROUTES?|URLS?|VIEWS?|HASH(?:ES)?)\b"),
    re.compile(r"\b(?:LINK|ROUTE|URL|VIEW|HASH)_ALIAS(?:ES)?\b"),
    re.compile(r"send_response\(\s*30[12378]\s*\)"),
    re.compile(r"['\"]/llama-ui['\"]"),
    re.compile(r"[?&]ui="),
    re.compile(r"['\"]/(?:language-practice|fullstacktest|compare-tts|modelsettings)(?:[/'\"?]|$)"),
)


def label_order_issue(label: str) -> str | None:
    """A broad category name must lead a compound label, with a colon before its specific part."""
    text = label.strip()
    if not text:
        return None
    if ": " in text:
        broad, specific = text.split(": ", 1)
        if broad.strip().casefold() in BROAD_TERMS and specific.strip():
            return None
        return f"{label!r} must start with a broad category and a colon"
    words = WORD.findall(text)
    broad_positions = [index for index, word in enumerate(words) if word.casefold() in BROAD_TERMS]
    if not broad_positions:
        return None
    if len(words) == 1 and broad_positions == [0]:
        return None
    return f"{label!r} must put the broad category first, as in 'Engines: LLM'"


def _label_rows(rows: object, source: str, field: str) -> list[tuple[str, str]]:
    if not isinstance(rows, list):
        return []
    return [(row[field], source) for row in rows if isinstance(row, dict) and isinstance(row.get(field), str)]


def _regex_labels(text: str, pattern: str, source: str) -> list[tuple[str, str]]:
    return [(match.group(1).strip(), source) for match in re.finditer(pattern, text)]


def _workbench_label_sources() -> list[tuple[str, str]]:
    metadata = ui_metadata.ui_metadata()
    rows = [
        row
        for field, key in (
            ("label", "views"),
            ("label", "view_groups"),
            ("label", "header_sliders"),
            ("label", "measurement_sections"),
            ("title", "model_groups"),
            ("title", "stages"),
            ("title", "coding"),
            ("title", "multilingual"),
            ("title", "listeners"),
        )
        for row in _label_rows(metadata.get(key), f"workbench {key}", field)
    ]
    rows += [(page.label, "speech page") for page in speech_views.SPEECH_PAGES]
    rows += [(value, "taxonomy family") for value in framework_taxonomy.FAMILY_TITLES.values()]
    rows += [(value, "taxonomy purpose") for value in framework_taxonomy.PURPOSE_TITLES.values()]
    rows += [(title, "taxonomy group") for _group, title in framework_taxonomy.EXTRA_GROUPS]
    rows += [(value, "taxonomy tool leaf") for value in framework_taxonomy.TOOL_LEAF_TITLES.values()]
    rows += [(value, "model category") for value in model_cfg.CATEGORY_LABELS.values()]
    rows += [(value, "engine group") for value in engine_view.ENGINE_GROUP_TITLES.values()]
    rows += _regex_labels(read(WORKBENCH_UI / "views" / "review.js"), r"card\('([^']+)'", "review card")
    rows += _regex_labels(read(WORKBENCH_UI / "speech" / "speech.html"), r"<label>([^<]+)", "speech label")
    for group in ("workbench", "services"):
        for row in ui_links.ui_links()[group]:
            label = row.get("label")
            if isinstance(label, str):
                rows.append((label, f"workbench link {group}"))
    return rows


def workbench_name_order_issues() -> list[str]:
    """Every Workbench, taxonomy, engine and speech label starts broad, then specific."""
    issues = []
    for label, source in _workbench_label_sources():
        problem = label_order_issue(label)
        if problem is not None:
            issues.append(f"{source}: {problem}")
    return issues


def _route_for_label(label: str) -> str | None:
    if ": " not in label:
        return None
    broad, specific = label.split(": ", 1)
    slug = specific.strip().casefold().replace(" ", "-")
    return f"/{broad.strip().casefold()}/{slug}/"


def route_order_issue(label: str, route: str) -> str | None:
    if "?" in route:
        return f"{label!r} route must not use a query string"
    expected = _route_for_label(label)
    if expected is not None and route != expected:
        return f"{label!r} route {route!r} must be {expected!r}"
    return None


def workbench_route_order_issues() -> list[str]:
    """Page route URLs are broad-first paths, never query-selected pages."""
    issues = []
    for page in speech_views.SPEECH_PAGES:
        problem = route_order_issue(page.label, page.route)
        if problem is not None:
            issues.append(f"speech page {problem}")
    for row in ui_links.ui_links()["workbench"]:
        label, href = row.get("label"), row.get("href")
        if not isinstance(label, str) or not isinstance(href, str):
            continue
        problem = route_order_issue(label, href)
        if problem is not None:
            issues.append(f"workbench link {problem}")
    return issues


def workbench_old_link_issues() -> list[str]:
    """No legacy link aliases, old redirects or alternate spelling of a canonical route."""
    issues: list[str] = []
    expected_routes = {page.route for page in speech_views.SPEECH_PAGES}
    if set(speech_assets.PAGE_ROUTES) != expected_routes:
        issues.append("speech page routes must use only the canonical route list")
    paths = [path for path in maintained_files() if path.suffix.lower() in {".py", ".js", ".cjs", ".html"}]
    paths.extend(sorted(WORKBENCH_UI.rglob("*.js")))
    seen: set[Path] = set()
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        source = read(path)
        for pattern in LEGACY_LINK_PATTERNS:
            match = pattern.search(source)
            if match:
                issues.append(f"{path.name}: legacy link alias or redirect {match.group(0)!r}")
    return issues


def workbench_refresh_issues() -> list[str]:
    """Workbench data loads once and refreshes on demand, with no background polling."""
    html = read(WORKBENCH_UI / "index.html")
    app_js = read(WORKBENCH_UI / "app.js")
    api_js = read(WORKBENCH_UI / "api.js")
    settings_js = read(WORKBENCH_UI / "settings.js") + read(WORKBENCH_UI / "settings_panels.js")
    issues: list[str] = []
    if 'id="refresh-workbench"' not in html:
        issues.append("workbench header needs the refresh-workbench button")
    for name, source in (("app.js", app_js), ("api.js", api_js), ("settings.js", settings_js)):
        if "setInterval(" in source:
            issues.append(f"{name} must refresh on demand, not poll with setInterval")
    if "api.refresh()" not in app_js or "refresh-workbench" not in app_js:
        issues.append("workbench refresh button must clear the API cache and reload the view")
    if "ttlFor" in api_js:
        issues.append("workbench API cache must last until refresh or a write action")
    if "export async function refresh" not in settings_js:
        issues.append("settings header needs an exported refresh for the shared refresh button")
    return issues


def workbench_inactive_folder_issues() -> list[str]:
    """Inactive catalog rows sit in a folder only while another row is running."""
    launcher = project_cfg.component("workbench").launcher_dir
    components = read(WORKBENCH_UI / "components.js") + read(WORKBENCH_UI / "table.js")
    links = read(WORKBENCH_UI / "views" / "links.js")
    harnesses = read(WORKBENCH_UI / "views" / "harnesses.js")
    issues: list[str] = []
    if "export function inactiveFolder" not in components or "'details'" not in components:
        issues.append("workbench components.js needs an inactiveFolder details group")
    if "export function resourceRows" not in components or "inactiveFolder(" not in components:
        issues.append("workbench components.js needs the shared active/inactive row renderer")
    if "!entries.some((entry) => entry.running)" not in components:
        issues.append("workbench resource rows must use one table when every row is inactive")
    for name, source in (("links.js", links), ("harnesses.js", harnesses)):
        if "resourceRows(" not in source:
            issues.append(f"{name} must render active and inactive rows through resourceRows")
    for family, relative in (("links", "ui_links.py"), ("harness", "harness/harnesses.py")):
        if '"active"' not in read(launcher / relative):
            issues.append(f"workbench {family} rows must carry the active flag")
    return issues


def workbench_error_surface_issues() -> list[str]:
    """Runtime errors surface in the page instead of being swallowed silently."""
    html = read(WORKBENCH_UI / "index.html")
    components = read(WORKBENCH_UI / "components.js") + read(WORKBENCH_UI / "table.js")
    app_js = read(WORKBENCH_UI / "app.js")
    settings_js = read(WORKBENCH_UI / "settings.js") + read(WORKBENCH_UI / "settings_panels.js")
    issues: list[str] = []
    if 'id="error-bar"' not in html:
        issues.append("workbench index.html needs an error-bar alert element")
    if "export function reportError" not in components:
        issues.append("workbench components.js needs an exported reportError")
    for name, source in (("app.js", app_js), ("settings.js", settings_js)):
        if "reportError(" not in source:
            issues.append(f"{name} must route caught errors through reportError")
    if "addEventListener('error'" not in app_js or "unhandledrejection" not in app_js:
        issues.append("workbench app.js must report window errors and unhandled rejections")
    return issues


def workbench_prose_issues() -> list[str]:
    """Workbench UI labels stay terse: no explanatory sentences in static literals."""
    issues: list[str] = []
    literal = re.compile(r"(['\"`])((?:\\.|(?!\1).)*)\1")
    for path in (*sorted(WORKBENCH_UI.rglob("*.js")), WORKBENCH_UI / "index.html"):
        source = read(path)
        source = re.sub(r"//[^\n]*", "", source)
        source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
        source = re.sub(r"<!--.*?-->", "", source, flags=re.S)
        for match in literal.finditer(source):
            value = match.group(2)
            if ui_contract.prose_value(value):
                issues.append(f"{path.name}: explanatory sentence in UI text {value[:60]!r}")
    return issues


def workbench_table_sort_issues() -> list[str]:
    """Every workbench table names its default order and shows current sort beside reset."""
    issues: list[str] = []
    components = read(WORKBENCH_UI / "components.js") + read(WORKBENCH_UI / "table.js")
    for needle in ("defaultSort", "Default order:", "Current order:", "Reset sorting"):
        if needle not in components:
            issues.append(f"workbench table component must keep {needle!r}")
    for path in sorted((WORKBENCH_UI / "views").glob("*.js")):
        source = path.read_text(encoding="utf-8")
        calls = len(re.findall(r"\btable\(", source))
        if calls and source.count("defaultSort") < calls:
            issues.append(f"{path.name} has a table call without defaultSort")
    styles = read(WORKBENCH_UI / "styles.css")
    if not re.search(r"\.table-wrap\s*\{[^}]*width:\s*fit-content", styles):
        issues.append("workbench tables must shrink to their content: .table-wrap width fit-content")
    if not re.search(r"\btable\s*\{[^}]*width:\s*auto", styles):
        issues.append("workbench tables must shrink to their content: table width auto")
    return issues


def workbench_measurement_issues() -> list[str]:
    """Real VRAM tables split on the backend default-framework flag, not UI framework lists."""
    issues: list[str] = []
    rows = models_view.measurement_rows(
        measurements=[
            {"model_id": "probe/default", "framework": DEFAULT_FRAMEWORKS["image"], "stage": "image"},
            {"model_id": "probe/other", "framework": "other-framework", "stage": "image"},
        ]
    )
    if [row.get("default") for row in rows] != [True, False]:
        issues.append("workbench measurement rows must flag default frameworks per stage")
    sections = ui_metadata.ui_metadata().get("measurement_sections")
    if not isinstance(sections, list) or [row.get("id") for row in sections if isinstance(row, dict)] != [
        "default_framework_default_model",
        "default_framework_other_model",
        "other_framework_default_model",
        "no_defaults",
    ]:
        issues.append("workbench measurement_sections must define the four default matrices")
    source = read(WORKBENCH_UI / "views" / "models.js")
    if "measurement_sections" not in source or "section.id" not in source or "row.section" not in source:
        issues.append("models view must render VRAM tables from backend measurement sections")
    return issues


def workbench_evidence_issues() -> list[str]:
    """Evidence uses one table with backend-exposed run content and media fields."""
    issues: list[str] = []
    annotations = getattr(evidence_view.RunRow, "__annotations__", {})
    for field in ("content_type", "media_types"):
        if field not in annotations:
            issues.append(f"workbench run rows must expose {field}")
    return issues + evidence_view_issues(read(WORKBENCH_UI / "views" / "evidence.js"))


def evidence_view_issues(source: str) -> list[str]:
    issues: list[str] = []
    if "<select" in source or "Benchmark and test evidence" in source:
        issues.append("evidence view must use filter toggles instead of a selector or split run card")
    for needle in (
        "api.runs",
        "api.logs",
        "api.logTail",
        "table(",
        "const COLUMNS",
        "detail-head",
        "detail-pane",
        "evidence-path",
    ):
        if needle not in source:
            issues.append(f"evidence view must render one unified table with clickable reading ({needle})")
    if "runTable" in source or "logs.render" in source:
        issues.append("evidence view must render runs and logs in one table")
    return issues


def workbench_harness_issues() -> list[str]:
    """Harness local routes must use the default coding backend through coding_local."""
    issues: list[str] = []
    framework = coding_local.default_framework()
    if framework != DEFAULT_FRAMEWORKS["llm-coding"]:
        issues.append("harness local backend must follow DEFAULT_FRAMEWORKS['llm-coding']")
    if framework not in coding_local.FRAMEWORK_PROVIDERS:
        issues.append(f"default coding backend {framework!r} has no local harness provider")
    if not coding_local.is_local_provider_id(coding_local.default_provider_id()):
        issues.append("default local coding provider is not recognized as a local route")
    source = read(project_cfg.component("workbench").launcher_dir / "harness" / "harnesses.py")
    if "strata_pi" in source:
        issues.append("workbench harnesses must not hardcode strata_pi for local routes")
    if "coding_local" not in source:
        issues.append("workbench harnesses must route local starts through coding_local")
    for name in ("pi_web.py",):
        module_source = read(project_cfg.BASE_DIR / "src" / "launchers" / "coding_agent" / name)
        if "is_local_provider_id" not in module_source:
            issues.append(f"{name} must recognize local provider ids through coding_local")
    expected = set(active_harness_ids())
    actual = {row.id for row in harness_defs.WEB_HARNESSES} | set(harness_defs.CLI_IDS)
    if actual != expected:
        issues.append(f"workbench harnesses {sorted(actual)} do not match active backend harnesses {sorted(expected)}")
    return issues


def nonlocal_provider_literal_issues(view_text: str, providers: list[dict[str, object]]) -> list[str]:
    """Provider ids and labels come from the backend metadata, not the workbench view."""
    issues: list[str] = []
    for row in providers:
        label, provider_id = row.get("label"), row.get("id")
        if isinstance(label, str) and label in view_text:
            issues.append(f"nonlocal view hardcodes provider label {label!r}")
        if isinstance(provider_id, str) and provider_id in view_text:
            issues.append(f"nonlocal view hardcodes provider id {provider_id!r}")
    return issues


def workbench_unit_toggle_issues(
    metadata: dict[str, object], html: str, app_js: str, api_js: str, components_js: str
) -> list[str]:
    issues: list[str] = []
    if metadata.get("memory_unit") not in ("GiB", "GB"):
        issues.append("workbench /api/ui memory_unit must be GiB or GB")
    units_value = metadata.get("memory_units")
    units = units_value if isinstance(units_value, list) else []
    if units != ["GiB", "GB"]:
        issues.append("workbench /api/ui memory_units must list GiB and GB")
    if 'id="memory-unit-toggle"' not in html:
        issues.append("workbench header needs the memory-unit-toggle button")
    if "ui.memory_unit" not in app_js or "api.setMemoryUnit" not in app_js:
        issues.append("workbench memory unit toggle must read /api/ui and persist through the API")
    if "/api/memory-unit" not in api_js:
        issues.append("workbench api client needs the memory unit POST route")
    if "setMemoryUnit" not in components_js or "GiB" not in components_js or "GB" not in components_js:
        issues.append("workbench components must own the GiB/GB formatter")
    if "GiB used" in app_js:
        issues.append("workbench GPU text must use the shared memory formatter")
    header_ids = ("ram-memory", "listener-count", "models-installed", "workbench-platform", "stage-rows")
    missing_headers = any(f'id="{name}"' not in html for name in header_ids)
    if missing_headers or "status.ram" not in app_js or "status.services" not in app_js:
        issues.append("workbench header must report GPU, RAM, stage rows, listeners, models and platform")
    return issues


def workbench_nonlocal_usage_issues(
    metadata: dict[str, object], api_js: str, server_source: str, view_source: str
) -> list[str]:
    """Nonlocal usage percentages come from the backend route, never view literals."""
    issues: list[str] = []
    if "/api/sub-usage" not in api_js or "/api/sub-usage" not in server_source:
        issues.append("sub usage route must be served and called by the workbench")
    if "api.subUsage()" not in view_source:
        issues.append("sub usage view must load percentages from /api/sub-usage")
    providers_value = metadata.get("nonlocal_providers")
    provider_rows: list[dict[str, object]] = []
    if isinstance(providers_value, list):
        provider_rows = [dict(row) for row in providers_value if isinstance(row, dict)]
    issues.extend(nonlocal_provider_literal_issues(view_source, provider_rows))
    return issues


def workbench_usage_issues() -> list[str]:
    """Nonlocal key usage and the global memory unit toggle stay backend-driven."""
    metadata = ui_metadata.ui_metadata()
    html = read(WORKBENCH_UI / "index.html")
    app_js = read(WORKBENCH_UI / "app.js")
    api_js = read(WORKBENCH_UI / "api.js")
    components_js = read(WORKBENCH_UI / "components.js") + read(WORKBENCH_UI / "table.js")
    view_source = read(WORKBENCH_UI / "views" / "nonlocal.js")
    launcher_dir = project_cfg.component("workbench").launcher_dir
    server_source = read(launcher_dir / "server.py") + read(launcher_dir / "routes.py")
    return [
        *workbench_unit_toggle_issues(metadata, html, app_js, api_js, components_js),
        *workbench_nonlocal_usage_issues(metadata, api_js, server_source, view_source),
    ]


def settings_layout_issues(html: str, settings_js: str) -> list[str]:
    """Settings: Model opens from the top-right controls as one embedded panel."""
    issues: list[str] = []
    marker = '<div class="topbar-controls">'
    controls = html.split(marker, 1)[1].split('<div class="topbar-actions">', 1)[0] if marker in html else ""
    for toggle in ("subusage-toggle", "model-settings-toggle", "memory-toggle"):
        if f'id="{toggle}"' not in controls:
            where = "top-right controls" if toggle == "model-settings-toggle" else "top-right slider row"
            issues.append(f"workbench {where} need {toggle}")
    for label in ("Controls", "Sliders"):
        if f">{label}<" not in controls:
            issues.append(f"workbench top-right rows need a {label} title")
    if 'id="subusage-panel"' not in html or 'id="memory-panel"' not in html:
        issues.append("workbench needs Usage: Sub and Memory slider panels")
    if 'id="speech-settings-toggle"' in html:
        issues.append("speech settings is named model settings")
    if 'id="model-settings-panel"' not in html or 'id="model-settings-body"' not in html:
        issues.append("workbench needs the model settings embed panel")
    if "model-settings" not in settings_js or "header_sliders" not in settings_js:
        issues.append("settings.js must wire the model settings toggle and panel from /api/ui metadata")
    return issues


def workbench_settings_layout_issues() -> list[str]:
    """Settings controls sit in the first tab row instead of the workbench header."""
    html = read(WORKBENCH_UI / "index.html")
    settings_js = read(WORKBENCH_UI / "settings.js") + read(WORKBENCH_UI / "settings_panels.js")
    return settings_layout_issues(html, settings_js)


MAX_VIEW_ROW_BUTTONS = 5


def view_row_size_issue(group: str, count: int) -> str | None:
    if count > MAX_VIEW_ROW_BUTTONS:
        return f"workbench tab row {group!r} has {count} buttons; maximum is {MAX_VIEW_ROW_BUTTONS}"
    return None


def workbench_speech_asset_issues() -> list[str]:
    """Speech pages load shared browser scripts from root-relative URLs."""
    text = read(WORKBENCH_UI / "speech" / "speech.html")
    issues = [
        f"speech page does not load /shared/browser/{name}"
        for name in ("pcm_audio.js", "speech_tools.js", "speech_client.js")
        if f'src="/shared/browser/{name}"' not in text
    ]
    if "../shared/browser/" in text:
        issues.append("speech page uses a relative shared browser script path")
    return issues


def workbench_display_timing_issues() -> list[str]:
    """Every Workbench view and embedded speech page reports its display time."""
    sources = (
        (read(WORKBENCH_UI / "index.html"), "view-display-time"),
        (read(WORKBENCH_UI / "app.js"), "Displayed ${elapsed} ms"),
        (read(WORKBENCH_UI / "app.js"), "firstRender ? 0 : performance.now()"),
        (read(WORKBENCH_UI / "app.js"), "dataset.viewDisplayMs"),
        (read(WORKBENCH_UI / "app.js"), "if (live) view.replaceChildren(holder);"),
        (read(WORKBENCH_UI / "speech" / "speech.html"), "workspace-display-time"),
        (read(WORKBENCH_UI / "speech" / "speech.html"), "speech-display-ready"),
        (read(WORKBENCH_UI / "views" / "tests.js"), "speech-display-ready"),
        (read(WORKBENCH_UI / "speech" / "practice-models.js"), "markDisplayReady"),
        (read(WORKBENCH_UI / "speech" / "practice-status.js"), "markDisplayReady"),
    )
    return [f"workbench display timing missing {needle!r}" for source, needle in sources if needle not in source]


def workbench_view_row_issues() -> list[str]:
    """Harnesses lead, then data, reference, review and UI pages."""
    metadata = ui_metadata.ui_metadata()
    groups = metadata.get("view_groups")
    order = [row.get("id") for row in groups if isinstance(row, dict)] if isinstance(groups, list) else []
    issues: list[str] = []
    if order != ["main", "data", "reference", "review", "tests"]:
        issues.append("workbench view_groups must be main, data, reference, review and tests")
    by_group: dict[str, list[str]] = {}
    topbar: list[str] = []
    for row in metadata.get("views", []):
        if not isinstance(row, dict) or not isinstance(row.get("group"), str):
            continue
        if row.get("topbar"):
            topbar.append(str(row.get("id")))
        else:
            by_group.setdefault(row["group"], []).append(str(row.get("id")))
    expected = {
        "main": ["harnesses", "links"],
        "data": ["datamodels", "enginesllm", "enginesother", "evidence"],
        "reference": ["docs", "taxonomy"],
        "review": ["review"],
        "tests": ["images", "practicelanguage", "testfullstack", "ttscompare"],
    }
    for group, ids in by_group.items():
        problem = view_row_size_issue(group, len(ids))
        if problem is not None:
            issues.append(problem)
    if by_group != expected:
        issues.append(f"workbench view-row tabs {by_group} do not match {expected}")
    if topbar:
        issues.append(f"workbench top-right views {topbar} must be empty")
    return issues


def workbench_shared_table_issues() -> list[str]:
    components = read(WORKBENCH_UI / "components.js") + read(WORKBENCH_UI / "table.js")
    issues = [
        f"workbench components.js needs {needle}"
        for needle in ("RESOURCE_COLUMNS", "resourceTable", "actionButtons", "toggleButton", "frameworkStatus")
        if needle not in components
    ]
    for name in ("harnesses.js", "links.js"):
        view = read(WORKBENCH_UI / "views" / name)
        if "resourceRows" not in view or "card(" not in view:
            issues.append(f"workbench {name} must render through the shared resource rows in a card")
        if name == "links.js" and ("toggleButton" not in view or "frameworkStatus" not in view):
            issues.append("workbench links.js must use the shared framework toggle")
    settings = read(WORKBENCH_UI / "settings.js") + read(WORKBENCH_UI / "settings_panels.js")
    if "toggleButton" not in settings or "actionButtons" not in settings:
        issues.append("workbench runtime table must use the shared toggle and model buttons")
    return issues + ui_contract.table_layout_issues()


def workbench_review_issues() -> list[str]:
    metadata = ui_metadata.ui_metadata()
    views = {row.get("id"): row for row in metadata.get("views", []) if isinstance(row, dict)}
    issues: list[str] = []
    if views.get("review", {}).get("label") != "Review" or views.get("review", {}).get("group") != "review":
        issues.append("workbench needs a Review tab in the review row")
    api_js = read(WORKBENCH_UI / "api.js")
    app_js = read(WORKBENCH_UI / "app.js")
    view = read(WORKBENCH_UI / "views" / "review.js")
    launcher_dir = project_cfg.component("workbench").launcher_dir
    server_source = read(launcher_dir / "server.py") + read(launcher_dir / "routes.py")
    checks = (
        ("review: () => getJson('/api/review')" in api_js, "workbench api.js needs /api/review"),
        ("review: review.render" in app_js, "workbench app.js needs the review renderer"),
        (
            "api.review()" in view and "Review: File types" in view and "Review: Sections" in view,
            "review view needs counts",
        ),
        ("/api/review" in server_source, "workbench server needs /api/review"),
    )
    issues.extend(message for passed, message in checks if not passed)
    return issues


def workbench_media_choice_issues() -> list[str]:
    metadata = ui_metadata.ui_metadata()
    rows = {row.get("id"): row for row in metadata.get("stages", []) if isinstance(row, dict)}
    issues: list[str] = []
    for stage in ("image", "videogen"):
        if rows.get(stage, {}).get("control") != "select":
            issues.append(f"workbench {stage} stage must expose a model select")
    speech = read(WORKBENCH_UI / "speech" / "speech.html")
    practice = read(WORKBENCH_UI / "speech" / "practice-models.js")
    video_js = read(WORKBENCH_UI / "shared" / "browser" / "video_generation.js")
    checks = (
        ('id="image-backend"' in speech and 'id="video-backend"' in speech, "speech page needs media backend selects"),
        ("image-backend" in practice and "video-backend" in practice, "practice models must sync media selects"),
        ("video-backend" in video_js, "video generation must read the video backend select"),
    )
    issues.extend(message for passed, message in checks if not passed)
    return issues


def _taxonomy_children(payload: dict[str, object], section_id: str) -> list[dict[str, object]]:
    sections = payload.get("sections")
    if not isinstance(sections, list):
        return []
    for section in sections:
        if not isinstance(section, dict) or section.get("id") != section_id:
            continue
        children = section.get("children")
        return [row for row in children if isinstance(row, dict)] if isinstance(children, list) else []
    return []


def workbench_taxonomy_issues() -> list[str]:
    """One family id keeps one title across the purpose tree and the engine groups."""
    payload = taxonomy_view.payload()
    purposes = {str(row.get("id")): str(row.get("title")) for row in _taxonomy_children(payload, "purposes")}
    frameworks = {str(row.get("id")): str(row.get("title")) for row in _taxonomy_children(payload, "frameworks")}
    issues = [
        f"taxonomy family {family} is {frameworks.get(family)!r} under frameworks but {title!r} under purposes"
        for family, title in purposes.items()
        if frameworks.get(family) != title
    ]
    if set(frameworks) != set(purposes):
        issues.append(
            f"taxonomy framework families {sorted(frameworks)} do not match purpose families {sorted(purposes)}"
        )
    return issues
