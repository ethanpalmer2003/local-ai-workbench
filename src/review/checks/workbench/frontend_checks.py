"""Workbench source checks for workspace, usage, review and display screens."""

import re

from src.config import project_config as project_cfg
from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from src.download.frameworks.framework_catalog import active_harness_ids
from src.launchers import coding_local
from src.launchers.shared.services import service_lifecycle
from src.launchers.speech.asr.shared import practice_runtime
from src.launchers.workbench import evidence_view, harness_defs, models_view, taxonomy_view, ui_metadata
from src.review.checks.workbench import ui_contract
from src.review.checks.workbench.frontend_core import WORKBENCH_UI, read


def _workbench_workspace_issues() -> list[str]:
    """Lifecycle group names are backend service owners, never stage names."""
    owners = set(practice_runtime.LIFECYCLE_SERVICE_OWNERS)
    used = set(practice_runtime.service_owners(shared=True, gemma=True, image=True, videogen=True).values()) | set(
        practice_runtime.service_owners(shared=False, gemma=False).values()
    )
    issues: list[str] = []
    if used != owners:
        issues.append("workspace service owner list and stage mapping disagree")
    overlap = sorted(owners & set(service_lifecycle.STAGES))
    if overlap:
        issues.append(f"workspace service owners reuse stage names: {', '.join(overlap)}")
    missing = sorted({"audiocpp", "llamacpp", "sdcpp", "comfyui"} - owners)
    if missing:
        issues.append(f"workspace service owners miss backend services: {', '.join(missing)}")
    proxy_owners = sorted(owner for owner in owners if "proxy" in owner)
    if proxy_owners:
        issues.append(f"workspace service owners name proxy processes: {', '.join(proxy_owners)}")
    processes = practice_runtime.service_owners(
        shared=True, gemma=True, image=True, videogen=True, processes=True
    ).values()
    if not set(processes):
        issues.append("workspace process groups are empty")
    return issues


def _workbench_refresh_issues() -> list[str]:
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


def _workbench_inactive_folder_issues() -> list[str]:
    """Inactive frameworks and harnesses sit in an Inactive folder, driven by the catalog flag."""
    launcher = project_cfg.component("workbench").launcher_dir
    components = read(WORKBENCH_UI / "components.js") + read(WORKBENCH_UI / "table.js")
    links = read(WORKBENCH_UI / "views" / "links.js")
    harnesses = read(WORKBENCH_UI / "views" / "harnesses.js")
    issues: list[str] = []
    if "export function inactiveFolder" not in components or "'details'" not in components:
        issues.append("workbench components.js needs an inactiveFolder details group")
    if "export function resourceRows" not in components or "inactiveFolder(" not in components:
        issues.append("workbench components.js needs the shared active/inactive row renderer")
    for name, source in (("links.js", links), ("harnesses.js", harnesses)):
        if "resourceRows(" not in source:
            issues.append(f"{name} must render active and inactive rows through resourceRows")
    for family, relative in (("links", "ui_links.py"), ("harness", "harnesses.py")):
        if '"active"' not in read(launcher / relative):
            issues.append(f"workbench {family} rows must carry the active flag")
    return issues


def _workbench_error_surface_issues() -> list[str]:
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


def _workbench_prose_issues() -> list[str]:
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


def _workbench_table_sort_issues() -> list[str]:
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


def _workbench_measurement_issues() -> list[str]:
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


def _workbench_evidence_issues() -> list[str]:
    """Evidence uses one table with backend-exposed run content and media fields."""
    issues: list[str] = []
    annotations = getattr(evidence_view.RunRow, "__annotations__", {})
    for field in ("content_type", "media_types"):
        if field not in annotations:
            issues.append(f"workbench run rows must expose {field}")
    return issues + _evidence_view_issues(read(WORKBENCH_UI / "views" / "evidence.js"))


def _evidence_view_issues(source: str) -> list[str]:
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


def _workbench_harness_issues() -> list[str]:
    """Harness local routes must use the default coding backend through coding_local."""
    issues: list[str] = []
    framework = coding_local.default_framework()
    if framework != DEFAULT_FRAMEWORKS["llm-coding"]:
        issues.append("harness local backend must follow DEFAULT_FRAMEWORKS['llm-coding']")
    if framework not in coding_local.FRAMEWORK_PROVIDERS:
        issues.append(f"default coding backend {framework!r} has no local harness provider")
    if not coding_local.is_local_provider_id(coding_local.default_provider_id()):
        issues.append("default local coding provider is not recognized as a local route")
    source = read(project_cfg.component("workbench").launcher_dir / "harnesses.py")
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


def _nonlocal_provider_literal_issues(view_text: str, providers: list[dict[str, object]]) -> list[str]:
    """Provider ids and labels come from the backend metadata, not the workbench view."""
    issues: list[str] = []
    for row in providers:
        label, provider_id = row.get("label"), row.get("id")
        if isinstance(label, str) and label in view_text:
            issues.append(f"nonlocal view hardcodes provider label {label!r}")
        if isinstance(provider_id, str) and provider_id in view_text:
            issues.append(f"nonlocal view hardcodes provider id {provider_id!r}")
    return issues


def _workbench_unit_toggle_issues(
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


def _workbench_nonlocal_usage_issues(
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
    issues.extend(_nonlocal_provider_literal_issues(view_source, provider_rows))
    return issues


def _workbench_usage_issues() -> list[str]:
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
        *_workbench_unit_toggle_issues(metadata, html, app_js, api_js, components_js),
        *_workbench_nonlocal_usage_issues(metadata, api_js, server_source, view_source),
    ]


def _settings_layout_issues(html: str, settings_js: str) -> list[str]:
    """Model settings opens from the top-right controls as one embedded panel."""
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
        issues.append("workbench needs Sub usage and Memory slider panels")
    if 'id="speech-settings-toggle"' in html:
        issues.append("speech settings is named model settings")
    if 'id="model-settings-panel"' not in html or 'id="model-settings-body"' not in html:
        issues.append("workbench needs the model settings embed panel")
    if "model-settings" not in settings_js or "header_sliders" not in settings_js:
        issues.append("settings.js must wire the model settings toggle and panel from /api/ui metadata")
    return issues


def _workbench_settings_layout_issues() -> list[str]:
    """Settings controls sit in the first tab row instead of the workbench header."""
    html = read(WORKBENCH_UI / "index.html")
    settings_js = read(WORKBENCH_UI / "settings.js") + read(WORKBENCH_UI / "settings_panels.js")
    return _settings_layout_issues(html, settings_js)


def _workbench_three_row_issues() -> list[str]:
    """Harnesses occupy the first row. data views sit in the middle. static pages last."""
    metadata = ui_metadata.ui_metadata()
    groups = metadata.get("view_groups")
    order = [row.get("id") for row in groups if isinstance(row, dict)] if isinstance(groups, list) else []
    if order != ["main", "data", "tests"]:
        return ["workbench view_groups must be main, data and tests"]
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
        "data": ["docs", "evidence", "llmengines", "models", "review", "taxonomy"],
        "tests": ["compare-tts", "fullstacktest", "images", "language-practice"],
    }
    if by_group != expected:
        return [f"workbench three-row tabs {by_group} do not match {expected}"]
    if topbar:
        return [f"workbench top-right views {topbar} must be empty"]
    return []


def _workbench_shared_table_issues() -> list[str]:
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


def _workbench_review_issues() -> list[str]:
    metadata = ui_metadata.ui_metadata()
    views = {row.get("id"): row for row in metadata.get("views", []) if isinstance(row, dict)}
    issues: list[str] = []
    if views.get("review", {}).get("label") != "Review" or views.get("review", {}).get("group") != "data":
        issues.append("workbench needs a Review tab in the data row")
    api_js = read(WORKBENCH_UI / "api.js")
    app_js = read(WORKBENCH_UI / "app.js")
    view = read(WORKBENCH_UI / "views" / "review.js")
    launcher_dir = project_cfg.component("workbench").launcher_dir
    server_source = read(launcher_dir / "server.py") + read(launcher_dir / "routes.py")
    checks = (
        ("review: () => getJson('/api/review')" in api_js, "workbench api.js needs /api/review"),
        ("review: review.render" in app_js, "workbench app.js needs the review renderer"),
        ("api.review()" in view and "By file type" in view and "By section" in view, "review view needs counts"),
        ("/api/review" in server_source, "workbench server needs /api/review"),
    )
    issues.extend(message for passed, message in checks if not passed)
    return issues


def _workbench_media_choice_issues() -> list[str]:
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


def _workbench_taxonomy_issues() -> list[str]:
    """One family id keeps one title across the purpose tree and the engine groups."""
    payload = taxonomy_view.payload()
    sections = {section["id"]: section for section in payload["sections"]}
    purposes = {row["id"]: row["title"] for row in sections["purposes"]["children"]}
    frameworks = {row["id"]: row["title"] for row in sections["frameworks"]["children"]}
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
