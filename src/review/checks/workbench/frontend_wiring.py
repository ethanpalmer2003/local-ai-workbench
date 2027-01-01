"""Check workbench front-end wiring, settings and backend group ownership."""

import ast
import re
from collections.abc import Iterable, Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import TypedDict
from urllib.parse import urlsplit

from src.config import launcher_speech as speech_cfg
from src.config import project_config as project_cfg
from src.config.models import api as model_cfg
from src.config.shared import speech_views
from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from src.launchers.shared.services import service_lifecycle
from src.launchers.speech.asr.shared import practice_runtime, stages
from src.launchers.speech.both.audiocpp import audiocpp_catalog
from src.launchers.workbench import endpoints, ui_links, ui_metadata
from src.review.checks.workbench import ui_contract
from src.review.checks.workbench.frontend_checks import _evidence_view_issues as _evidence_view_issues
from src.review.checks.workbench.frontend_checks import (
    _nonlocal_provider_literal_issues as _nonlocal_provider_literal_issues,
)
from src.review.checks.workbench.frontend_checks import _settings_layout_issues as _settings_layout_issues
from src.review.checks.workbench.frontend_checks import (
    _workbench_error_surface_issues as _workbench_error_surface_issues,
)
from src.review.checks.workbench.frontend_checks import _workbench_evidence_issues as _workbench_evidence_issues
from src.review.checks.workbench.frontend_checks import _workbench_harness_issues as _workbench_harness_issues
from src.review.checks.workbench.frontend_checks import (
    _workbench_inactive_folder_issues as _workbench_inactive_folder_issues,
)
from src.review.checks.workbench.frontend_checks import _workbench_measurement_issues as _workbench_measurement_issues
from src.review.checks.workbench.frontend_checks import _workbench_media_choice_issues as _workbench_media_choice_issues
from src.review.checks.workbench.frontend_checks import (
    _workbench_nonlocal_usage_issues as _workbench_nonlocal_usage_issues,
)
from src.review.checks.workbench.frontend_checks import _workbench_prose_issues as _workbench_prose_issues
from src.review.checks.workbench.frontend_checks import _workbench_refresh_issues as _workbench_refresh_issues
from src.review.checks.workbench.frontend_checks import _workbench_review_issues as _workbench_review_issues
from src.review.checks.workbench.frontend_checks import (
    _workbench_settings_layout_issues as _workbench_settings_layout_issues,
)
from src.review.checks.workbench.frontend_checks import _workbench_shared_table_issues as _workbench_shared_table_issues
from src.review.checks.workbench.frontend_checks import _workbench_table_sort_issues as _workbench_table_sort_issues
from src.review.checks.workbench.frontend_checks import _workbench_taxonomy_issues as _workbench_taxonomy_issues
from src.review.checks.workbench.frontend_checks import _workbench_three_row_issues as _workbench_three_row_issues
from src.review.checks.workbench.frontend_checks import _workbench_unit_toggle_issues as _workbench_unit_toggle_issues
from src.review.checks.workbench.frontend_checks import _workbench_usage_issues as _workbench_usage_issues
from src.review.checks.workbench.frontend_core import (
    SETTINGS_CONTRACTS,
    SETTINGS_OPTIONAL,
    SETTINGS_READ,
    WORKBENCH_UI,
    _relative,
    dom_id_issues,
    frontend_files,
    label_literal_issues,
    line_at,
    literal_issues,
    literal_keys,
    path_issues,
    read,
)
from src.review.checks.workbench.frontend_literals import backend_owned_labels as _backend_owned_labels
from src.review.checks.workbench.frontend_literals import backend_owned_literals as _backend_owned_literals
from src.review.core.reuse import MAX_REPORTED
from src.shared import file_sets
from src.shared.file_sets import maintained_files
from src.shared.section_output import emit_capped


def _workbench_shell_files() -> list[Path]:
    """Workbench shell JS/HTML, excluding the public speech workspace and browser libraries."""
    hosted = (WORKBENCH_UI / "speech", WORKBENCH_UI / "shared")
    return [
        path
        for path in frontend_files()
        if path.is_relative_to(WORKBENCH_UI) and not any(path.is_relative_to(folder) for folder in hosted)
    ]


def _workbench_data_issues() -> list[str]:
    """Workbench shell UI data and labels come from the backend API, not repeated literals."""
    files = _workbench_shell_files()
    combinations = (item for item in stages.COMBINATIONS if item not in stages.STAGES)
    return literal_issues(files, _backend_owned_literals(combinations)) + label_literal_issues(
        files, _backend_owned_labels()
    )


SURFACE_ROUTE_PATTERN = r"(?<![A-Za-z0-9_./-]){token}(?![A-Za-z0-9_./-])"
JS_LITERAL = re.compile(r"""(['"`])((?:\\.|(?!\1).)*)\1""")


def _add_route_tokens(tokens: dict[str, str], route: str, owner: str) -> None:
    for value in (route, route.rstrip("/")):
        if value:
            tokens[value] = owner


def _add_label_tokens(tokens: dict[str, str], rows: object, owner: str) -> None:
    if not isinstance(rows, list):
        return
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("label"), str):
            tokens[row["label"]] = owner


def _surface_tokens() -> dict[str, str]:
    """Every renamable UI surface string, with the backend object that defines it."""
    metadata = ui_metadata.ui_metadata()
    tokens: dict[str, str] = {}
    _add_label_tokens(tokens, metadata.get("views", []), "workbench view label")
    _add_label_tokens(tokens, metadata.get("header_sliders", []), "workbench slider label")
    for field in speech_views.SPEECH_PAGES:
        tokens[field.label] = "speech page label"
        _add_route_tokens(tokens, field.route, "speech page route")
    routes = metadata.get("routes", {})
    if isinstance(routes, dict):
        for key, value in routes.items():
            if isinstance(value, str):
                _add_route_tokens(tokens, value, f"workbench route {key}")
                tokens[str(key)] = f"workbench route key {key}"
    return tokens


def _surface_value_hits(value: str, ordered: Sequence[tuple[str, str]]) -> list[tuple[str, str]]:
    """The surface tokens copied into one literal or attribute value."""
    hits: list[tuple[str, str]] = []
    for surface, owner in ordered:
        if not surface:
            continue
        if surface.startswith("/"):
            if re.search(SURFACE_ROUTE_PATTERN.format(token=re.escape(surface)), value):
                hits.append((surface, owner))
        elif value == surface:
            hits.append((surface, owner))
    return hits


def _surface_literal_hits(text: str, tokens: Mapping[str, str]) -> list[tuple[int, str, str]]:
    """Line, hardcoded surface token, and owner for one browser source block."""
    hits: list[tuple[int, str, str]] = []
    ordered = sorted(tokens.items(), key=lambda item: -len(item[0]))
    for match in JS_LITERAL.finditer(text):
        value = match.group(2).strip()
        line = text.count("\n", 0, match.start()) + 1
        hits.extend((line, surface, owner) for surface, owner in _surface_value_hits(value, ordered))
    return hits


def _html_surface_hits(text: str, tokens: Mapping[str, str]) -> list[tuple[int, str, str]]:
    """Surface hits in HTML attributes, static text nodes and inline scripts."""
    hits: list[tuple[int, str, str]] = []
    ordered = sorted(tokens.items(), key=lambda item: -len(item[0]))
    for match in re.finditer(r"<script\b[^>]*>([\s\S]*?)</script>", text, re.I):
        offset = text.count("\n", 0, match.start(1))
        for line, surface, owner in _surface_literal_hits(match.group(1), tokens):
            hits.append((offset + line, surface, owner))
    for number, line in enumerate(text.splitlines(), start=1):
        values = [match.group(1).strip() for match in re.finditer(r"""\b[\w:-]+\s*=\s*["']([^"']*)["']""", line)]
        values += [match.group(1).strip() for match in re.finditer(r">([^<>]+)<", line)]
        for value in values:
            hits.extend((number, surface, owner) for surface, owner in _surface_value_hits(value, ordered))
    return hits


def _surface_literal_issues(paths: Iterable[Path], tokens: Mapping[str, str]) -> list[str]:
    """Hardcoded UI surface labels and routes in browser files instead of backend metadata."""
    issues: list[str] = []
    for path in paths:
        if path.suffix.lower() not in {".js", ".html"} or "tests" in path.parts:
            continue
        relative = _relative(path)
        text = read(path)
        hits = (
            _html_surface_hits(text, tokens) if path.suffix.lower() == ".html" else _surface_literal_hits(text, tokens)
        )
        seen: set[tuple[int, str]] = set()
        for line, token, owner in hits:
            if (line, token) in seen:
                continue
            seen.add((line, token))
            issues.append(f"{relative}:{line}: hardcoded {owner} {token!r}; read it from /api/ui or speech-views.js")
    return issues


def _frontend_surface_duplication_issues() -> list[str]:
    """No browser file may redefine a backend-owned view or speech page label or route."""
    return _surface_literal_issues(frontend_files(), _surface_tokens())


def _python_surface_owners(paths: Iterable[Path], tokens: Iterable[str]) -> dict[str, set[str]]:
    """Python modules holding each surface string as a literal constant."""
    wanted = {token for token in tokens if token}
    owners: dict[str, set[str]] = {}
    for path in paths:
        if path.suffix.lower() != ".py":
            continue
        relative = _relative(path)
        if file_sets.is_test_case(relative) or relative.startswith("src/review/"):
            continue
        try:
            tree = ast.parse(read(path))
        except SyntaxError:
            continue
        values = {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in wanted
        }
        for value in values:
            owners.setdefault(value, set()).add(relative)
    return owners


def _python_surface_duplication_issues() -> list[str]:
    """A surface label or route is defined in one Python module, then imported everywhere else."""
    metadata = ui_metadata.ui_metadata()
    labels = {
        row["label"]
        for row in metadata.get("views", []) + metadata.get("header_sliders", [])
        if isinstance(row, dict) and isinstance(row.get("label"), str)
    }
    labels.update(page.label for page in speech_views.SPEECH_PAGES)
    tokens = {label for label in labels if " " in label or "-" in label}
    for key, value in metadata.get("routes", {}).items():
        if isinstance(value, str):
            tokens.update(route for route in (value, value.rstrip("/")) if route)
            tokens.add(str(key))
    for page in speech_views.SPEECH_PAGES:
        tokens.update(route for route in (page.route, page.route.rstrip("/")) if route)
    owners = _python_surface_owners(maintained_files(), tokens)
    return [
        f"UI surface value {token!r} is defined in several Python modules {sorted(files)}; keep one owner and import it"
        for token, files in sorted(owners.items())
        if len(files) > 1
    ]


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


def _workbench_service_issues() -> list[str]:
    """Service categories come from the default framework map, not the workbench endpoint table."""
    issues: list[str] = []
    fields = getattr(endpoints.ServiceEndpoint, "__dataclass_fields__", {})
    if "category" in fields:
        issues.append("workbench ServiceEndpoint owns categories; derive them from DEFAULT_FRAMEWORKS")
    defaults = {framework_id for framework_id in DEFAULT_FRAMEWORKS.values() if framework_id is not None}
    missing = sorted(defaults - set(endpoints.SERVICE_ENDPOINTS))
    if missing:
        issues.append(f"workbench default frameworks {missing} have no service endpoint")
    for category, framework_id in DEFAULT_FRAMEWORKS.items():
        if framework_id is not None and category not in endpoints.service_categories(framework_id):
            issues.append(f"workbench default framework {framework_id} does not claim category {category}")
    for service_id in endpoints.SERVICE_ENDPOINTS:
        categories = endpoints.service_categories(service_id)
        if any(DEFAULT_FRAMEWORKS.get(category) != service_id for category in categories):
            issues.append(f"workbench service {service_id} claims a non-default category")
    return issues


def _stage_row_issues(row: object) -> list[str]:
    """One stage row mirrors the backend title and control."""
    if not isinstance(row, dict):
        return []
    stage = row.get("id")
    if not isinstance(stage, str):
        return []
    issues: list[str] = []
    if row.get("title") != service_lifecycle.STAGE_TITLES.get(stage):
        issues.append(f"workbench stage {stage!r} title is not the backend stage title")
    if row.get("categories") != list(service_lifecycle.STAGE_FAMILIES.get(stage, ())):
        issues.append(f"workbench stage {stage!r} categories are not the backend stage family")
    expected_control = "select" if stage in service_lifecycle.SELECT_STAGES else "model"
    if row.get("control") != expected_control:
        issues.append(f"workbench stage {stage!r} control is not the backend control")
    return issues


def _stage_html_issues() -> list[str]:
    """Static stage tabs and modes in index.html bypass backend metadata."""
    index_html = read(WORKBENCH_UI / "index.html")
    issues: list[str] = []
    if re.search(r"\bdata-stage\s*=", index_html):
        issues.append("workbench index.html hardcodes stage tabs; render them from backend metadata")
    if "<option" in index_html:
        issues.append("workbench index.html hardcodes stage options; render them from backend metadata")
    return issues


def _stage_family_issues() -> list[str]:
    """Every model category belongs to exactly one eviction stage family."""
    covered = [category for categories in service_lifecycle.STAGE_FAMILIES.values() for category in categories]
    issues = []
    repeated = sorted({category for category in covered if covered.count(category) > 1})
    if repeated:
        issues.append(f"workbench model categories belong to several stage families: {repeated}")
    missing = sorted(set(model_cfg.CATEGORIES) - set(covered))
    if missing:
        issues.append(f"workbench stage families do not cover model categories {missing}")
    unknown = sorted(set(covered) - set(model_cfg.CATEGORIES) - {"asr-multilingual"})
    if unknown:
        issues.append(f"workbench stage families name unknown model categories {unknown}")
    return issues


def _workbench_stage_issues(metadata: dict[str, object]) -> list[str]:
    """Workbench stage tabs and titles mirror the backend stage owner."""
    stages = metadata.get("stages")
    if not isinstance(stages, list):
        return ["workbench /api/ui metadata has no stages"]
    issues: list[str] = []
    ids = [row.get("id") for row in stages if isinstance(row, dict)]
    expected_stages = list(service_lifecycle.STAGES)
    if ids != expected_stages:
        issues.append(f"workbench stages {ids} do not mirror backend stages {expected_stages}")
    for row in stages:
        issues.extend(_stage_row_issues(row))
    expected_modes = [{"id": mode, "title": service_lifecycle.MODE_TITLES[mode]} for mode in service_lifecycle.MODES]
    if metadata.get("stage_modes") != expected_modes:
        issues.append("workbench stage modes do not mirror backend MODES and MODE_TITLES")
    return issues + _stage_html_issues() + _stage_family_issues()


CONTAINER_FREE_BODY_IDS = frozenset({"loadingbar", "settings-backdrop"})
CONTAINER_FREE_BODY_CLASSES = frozenset({"slider-panel"})


class _HtmlNode(TypedDict):
    tag: str
    id: str
    classes: set[str]


class _PageLayoutParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.stack: list[_HtmlNode] = []
        self.body_children: list[_HtmlNode] = []
        self.search_in_page = False
        self.view_in_page = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        node: _HtmlNode = {"tag": tag, "id": values.get("id", ""), "classes": set(values.get("class", "").split())}
        parent = self.stack[-1] if self.stack else None
        if parent is not None and parent["tag"] == "body":
            self.body_children.append(node)
        if "page" not in node["classes"]:
            in_page = any("page" in item["classes"] for item in self.stack)
            if in_page and node["id"] == "page-search":
                self.search_in_page = True
            if in_page and node["id"] == "view" and tag == "main":
                self.view_in_page = True
        self.stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] == tag:
                self.stack[index:] = []
                break


def _page_body_issues(parser: _PageLayoutParser) -> list[str]:
    issues: list[str] = []
    pages = [node for node in parser.body_children if "page" in node["classes"]]
    if len(pages) != 1:
        issues.append("workbench index.html needs exactly one .page container")
    for node in parser.body_children:
        if node["tag"] == "script" or "page" in node["classes"]:
            continue
        if node["id"] in CONTAINER_FREE_BODY_IDS or node["classes"] & CONTAINER_FREE_BODY_CLASSES:
            continue
        issues.append(f"workbench body element {node['tag']}#{node['id']} must sit inside .page")
    if not parser.search_in_page:
        issues.append("workbench page search must sit inside the .page container")
    if not parser.view_in_page:
        issues.append("workbench view must sit inside the .page container")
    return issues


def _page_container_css_issues(styles: str) -> list[str]:
    page_rule = styles.split(".page {", 1)[1].split("}", 1)[0] if ".page {" in styles else ""
    view_rule = styles.split("#view {", 1)[1].split("}", 1)[0] if "#view {" in styles else ""
    issues: list[str] = []
    if "width: min(1320px, 100%)" not in page_rule or "margin: auto" not in page_rule:
        issues.append("workbench .page container must own the shared width and margin")
    normalized = " ".join(view_rule.split())
    if normalized != "width: 100%; margin: 0; padding: 0;":
        issues.append("workbench #view must fill .page with no own margin or padding")
    return issues


def _html_container_issues() -> list[str]:
    """Every page-level flow element shares the one .page container. fixed overlays may sit outside it."""
    parser = _PageLayoutParser()
    parser.feed(read(WORKBENCH_UI / "index.html"))
    return _page_body_issues(parser) + _page_container_css_issues(read(WORKBENCH_UI / "styles.css"))


def _workbench_view_issues(metadata: dict[str, object]) -> list[str]:
    """Workbench nav tabs and labels come from /api/ui views, not an app.js list."""
    views = metadata.get("views")
    groups = metadata.get("view_groups")
    if not isinstance(views, list) or not isinstance(groups, list):
        return ["workbench /api/ui metadata has no views or view_groups"]
    issues: list[str] = []
    group_ids = {row.get("id") for row in groups if isinstance(row, dict)}
    ids: list[str] = []
    for row in views:
        if not isinstance(row, dict):
            issues.append("workbench view entry is not an object")
            continue
        view_id, label, group = row.get("id"), row.get("label"), row.get("group")
        if not isinstance(view_id, str) or not isinstance(label, str):
            issues.append("workbench view needs string id and label")
            continue
        if group not in group_ids:
            issues.append(f"workbench view {view_id!r} names unknown group {group!r}")
        ids.append(view_id)
    if len(set(ids)) != len(ids):
        issues.append("workbench views contain duplicate ids")
    if metadata.get("default_view") not in ids:
        issues.append("workbench default_view is not a backend view id")
    app_js = read(WORKBENCH_UI / "app.js")
    match = re.search(r"const RENDERERS = \{([^}]*)\}", app_js)
    renderers = set(re.findall(r"(\w+)\s*:", match.group(1))) if match else set()
    expected = {str(row.get("renderer", row.get("id"))) for row in views if isinstance(row, dict)}
    if renderers != expected:
        issues.append(f"workbench renderers {sorted(renderers)} do not match backend renderers {sorted(expected)}")
    if "const VIEWS =" in app_js:
        issues.append("workbench app.js declares its own VIEWS; render tabs from /api/ui views")
    return issues


SURFACE_SEPARATORS = re.compile(r"[^a-z0-9]+")
HEADER_SETTING_ROUTE_KEYS = frozenset({"modelsettings"})


def _canonical_surface_name(value: str) -> str:
    return SURFACE_SEPARATORS.sub("", value.lower())


def _link_name_issues(link_id: str, label: str, href: str) -> list[str]:
    issues: list[str] = []
    if _canonical_surface_name(label) != _canonical_surface_name(link_id):
        issues.append(f"workbench UI {link_id!r} label {label!r} must use the same name")
    if href.startswith("/") and not href.startswith("/gateway/"):
        split = urlsplit(href)
        if not split.query and split.path.strip("/") != link_id:
            issues.append(f"workbench UI {link_id!r} URL {href!r} must use the same name")
    return issues


def _view_name_issues(views: Sequence[Mapping[str, object]]) -> tuple[dict[str, str], list[str]]:
    labels: dict[str, str] = {}
    issues: list[str] = []
    for row in views:
        view_id, label = row.get("id"), row.get("label")
        if not isinstance(view_id, str) or not isinstance(label, str):
            continue
        labels[view_id] = label
        label_key = _canonical_surface_name(label)
        id_key = _canonical_surface_name(view_id)
        if not (label_key == id_key or label_key.startswith(id_key)):
            issues.append(f"workbench view {view_id!r} label {label!r} must use the same name")
    return labels, issues


def _link_row_issues(
    links: Sequence[Mapping[str, object]], routes: Mapping[str, object]
) -> tuple[dict[str, Mapping[str, object]], list[str]]:
    rows: dict[str, Mapping[str, object]] = {}
    issues: list[str] = []
    for row in links:
        link_id, label, href = row.get("id"), row.get("label"), row.get("href")
        if not isinstance(link_id, str) or not isinstance(label, str) or not isinstance(href, str):
            continue
        if link_id == "workbench":
            continue
        rows[link_id] = row
        if link_id not in routes:
            issues.append(f"workbench UI {link_id!r} has no route key")
        issues.extend(_link_name_issues(link_id, label, href))
    return rows, issues


def _service_name_issues(services: Sequence[Mapping[str, object]]) -> tuple[set[str], list[str]]:
    service_ids: set[str] = set()
    issues: list[str] = []
    for row in services:
        service_id, label = row.get("id"), row.get("label")
        if not isinstance(service_id, str) or not isinstance(label, str):
            continue
        service_ids.add(service_id)
        if _canonical_surface_name(label) != _canonical_surface_name(service_id):
            issues.append(f"workbench service {service_id!r} label {label!r} must use the same name")
    return service_ids, issues


def _route_key_issues(
    routes: Mapping[str, object],
    link_rows: Mapping[str, Mapping[str, object]],
    service_ids: set[str],
    view_ids: set[str],
) -> list[str]:
    issues: list[str] = []
    for key in routes:
        represented = key in link_rows or key in service_ids or key in view_ids or key in HEADER_SETTING_ROUTE_KEYS
        if not represented:
            issues.append(f"workbench route key {key!r} has no UI surface")
        if key.endswith("_page"):
            issues.append(f"workbench route key {key!r} is a duplicate page alias")
    return issues


def _view_link_issues(
    view_labels: dict[str, str], routes: Mapping[str, object], link_rows: Mapping[str, Mapping[str, object]]
) -> list[str]:
    issues: list[str] = []
    for view_id, label in view_labels.items():
        if view_id not in routes:
            continue
        row = link_rows.get(view_id)
        if row is not None and row.get("label") != label:
            issues.append(f"workbench view {view_id!r} and Links row must use the same name")
    return issues


def _surface_naming_issues(
    views: Sequence[Mapping[str, object]],
    routes: Mapping[str, object],
    links: Sequence[Mapping[str, object]],
    services: Sequence[Mapping[str, object]] | None = None,
) -> list[str]:
    """One canonical name per workbench UI surface across view, route key, label and URL."""
    view_labels, issues = _view_name_issues(views)
    link_rows, link_issues = _link_row_issues(links, routes)
    service_ids, service_issues = _service_name_issues([] if services is None else services)
    return (
        issues
        + link_issues
        + service_issues
        + _route_key_issues(routes, link_rows, service_ids, set(view_labels))
        + _view_link_issues(view_labels, routes, link_rows)
    )


def _workbench_naming_issues(metadata: dict[str, object]) -> list[str]:
    views = metadata.get("views")
    routes = metadata.get("routes")
    link_rows = ui_links.ui_links()
    links, services = link_rows.get("workbench", []), link_rows.get("services", [])
    if not isinstance(views, list) or not isinstance(routes, dict) or not isinstance(links, list):
        return ["workbench naming audit needs views, routes and Links rows"]
    typed_views = [row for row in views if isinstance(row, dict)]
    typed_links = [row for row in links if isinstance(row, dict)]
    typed_services = [row for row in services if isinstance(row, dict)] if isinstance(services, list) else []
    return _surface_naming_issues(typed_views, routes, typed_links, typed_services)


def _workbench_link_issues() -> list[str]:
    """Links rows need a direct URL. service rows must name a configured service and carry its active flag."""
    issues: list[str] = []
    link_rows = ui_links.ui_links()
    for group in ("workbench", "services"):
        for row in link_rows.get(group, []):
            if not isinstance(row, dict):
                continue
            if not row.get("direct"):
                issues.append(f"workbench Links row {row.get('id')!r} needs a direct URL")
            if group != "services":
                continue
            service_id = row.get("id")
            if service_id not in ui_links.SERVICE_ENDPOINTS:
                issues.append(f"workbench Links service {service_id!r} is not a configured service")
            if not isinstance(row.get("active"), bool):
                issues.append(f"workbench Links service {service_id!r} needs an active flag")
    return issues


def _endpoint_link_issues(row: dict[str, object], service_endpoints: dict[str, endpoints.ServiceEndpoint]) -> list[str]:
    service_id = str(row["id"])
    endpoint = service_endpoints.get(service_id) or endpoints.LISTENER_ENDPOINTS.get(service_id)
    if endpoint is None:
        return [f"Links row {service_id!r} has no workbench endpoint"]
    issues: list[str] = []
    direct_port = endpoint.internal_port if endpoint.internal_port is not None else endpoint.port
    expected_direct = f"http://127.0.0.1:{direct_port}/"
    expected_proxy = f"http://127.0.0.1:{endpoint.port}/" if endpoint.internal_port is not None else ""
    if row["direct"] != expected_direct:
        issues.append(f"Links row {service_id!r} direct URL must derive from its endpoint")
    if row["proxy"] != expected_proxy:
        issues.append(f"Links row {service_id!r} proxy URL must derive from its endpoint")
    expected_gateway = endpoints.gateway_href(service_id)
    if row["gateway"] != expected_gateway:
        issues.append(f"Links row {service_id!r} gateway must derive from its endpoint")
    return issues


def _workbench_endpoint_issues() -> list[str]:
    """Endpoints own ports, gateway exposure and URL rows. The runtime table only renders them."""
    service_endpoints = endpoints.SERVICE_ENDPOINTS
    issues: list[str] = []
    for row in ui_links.ui_links()["services"]:
        issues.extend(_endpoint_link_issues(row, service_endpoints))
    for service_id, link in ui_metadata.GATEWAY_LINKS.items():
        expected = endpoints.gateway_href(service_id)
        if not expected or link["href"] != expected:
            issues.append(f"gateway link for {service_id!r} must be its /gateway/<id>/ UI root")
    for service_id, endpoint in service_endpoints.items():
        if not isinstance(endpoint.gateway, bool):
            issues.append(f"endpoint {service_id!r} gateway must be a bool exposure flag")
    return issues


def _workbench_group_issues() -> list[str]:
    """Workbench tabs, endpoints, owners and harness routes must mirror backend ownership."""
    metadata = ui_metadata.ui_metadata()
    return [
        *_workbench_service_issues(),
        *_workbench_stage_issues(metadata),
        *_workbench_view_issues(metadata),
        *_workbench_naming_issues(metadata),
        *_workbench_link_issues(),
        *_workbench_endpoint_issues(),
        *_workbench_workspace_issues(),
        *_workbench_harness_issues(),
        *_workbench_measurement_issues(),
        *_workbench_evidence_issues(),
        *_workbench_usage_issues(),
        *_workbench_settings_layout_issues(),
        *_workbench_refresh_issues(),
        *_workbench_error_surface_issues(),
        *_html_container_issues(),
        *_workbench_inactive_folder_issues(),
        *_workbench_prose_issues(),
        *_workbench_table_sort_issues(),
        *_workbench_three_row_issues(),
        *_workbench_shared_table_issues(),
        *ui_contract.collapsible_issues(),
        *_workbench_review_issues(),
        *_workbench_media_choice_issues(),
        *_workbench_taxonomy_issues(),
    ]


def _emitted_keys(launcher: str) -> set[str]:
    """Keys of the settings object the launcher emits, plus the keys of a `**` expansion."""
    keys, expands = literal_keys(read(project_cfg.BASE_DIR / launcher))
    if expands:
        keys |= set(audiocpp_catalog.streaming_defaults(speech_cfg.AUDIOCPP_SERVICE))
    return keys


def _fixture_keys(path: Path, name: str) -> set[str]:
    text = read(path)
    keys = set()
    block = re.search(rf"{name}\s*:\s*\{{([^}}]*)\}}", text)
    if block:
        keys |= set(re.findall(r"(\w+)\s*:", block.group(1)))
    keys |= set(re.findall(rf"{name}\.(\w+)\s*=", text))
    return keys


def _settings_issues() -> list[str]:
    issues = []
    for launcher, name, readers, fixture_path in SETTINGS_CONTRACTS:
        reads: set[str] = set()
        optional: set[str] = set()
        read_at: dict[str, tuple[str, int]] = {}
        for relative in readers:
            text = read(project_cfg.BASE_DIR / relative)
            for match in SETTINGS_READ.finditer(text):
                reads.add(match.group(1))
                read_at.setdefault(match.group(1), (relative, line_at(text, match.start())))
            optional |= set(SETTINGS_OPTIONAL.findall(text))
        for key in sorted(reads - _emitted_keys(launcher)):
            where, number = read_at[key]
            issues.append(f"{where}:{number}: '{name}.{key}' is read but never emitted")
        fixture = project_cfg.BASE_DIR / fixture_path
        fixture_text = read(fixture)
        block = re.search(rf"{name}\s*:\s*\{{", fixture_text)
        for key in sorted((reads - optional) - _fixture_keys(fixture, name)):
            place = f"{_relative(fixture)}:{line_at(fixture_text, block.start())}" if block else _relative(fixture)
            issues.append(f"{place}: '{name}.{key}' is read by the script but not provided")
    return issues


def main() -> int:
    issues = (
        path_issues()
        + dom_id_issues()
        + _settings_issues()
        + _workbench_data_issues()
        + _frontend_surface_duplication_issues()
        + _python_surface_duplication_issues()
        + _workbench_group_issues()
        + ui_contract.all_issues()
    )
    emit_capped(issues, MAX_REPORTED)
    print(f"[{'FAIL' if issues else 'OK'}] Front-end wiring: {len(frontend_files())} files, {len(issues)} issues")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
