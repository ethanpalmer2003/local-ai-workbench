"""Check workbench front-end wiring, settings and backend group ownership."""

import ast
import re
from collections.abc import Iterable, Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.shared import speech_views
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.download.frameworks.framework_catalog import active_harness_ids
from scripts.launchers import coding_local
from scripts.launchers.shared.services import service_lifecycle
from scripts.launchers.speech.asr.shared import practice_runtime, stages
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog
from scripts.launchers.workbench import (
    endpoints,
    evidence_view,
    harness_defs,
    models_view,
    taxonomy_view,
    ui_links,
    ui_metadata,
)
from scripts.review.checks.workbench import ui_contract
from scripts.review.checks.workbench.frontend_core import (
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
from scripts.review.checks.workbench.frontend_literals import backend_owned_labels as _backend_owned_labels
from scripts.review.checks.workbench.frontend_literals import backend_owned_literals as _backend_owned_literals
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared import file_sets
from scripts.shared.file_sets import maintained_files
from scripts.shared.section_output import emit_capped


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
    """Every renamable UI surface string, with the backend object that owns it."""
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
        if file_sets.is_test_case(relative) or relative.startswith("scripts/review/"):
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


class _PageLayoutParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.stack: list[dict[str, object]] = []
        self.body_children: list[dict[str, object]] = []
        self.search_in_page = False
        self.view_in_page = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        node = {"tag": tag, "id": values.get("id", ""), "classes": set(values.get("class", "").split())}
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
    """Every page-level flow element shares the one .page container; fixed overlays may sit outside it."""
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


def _endpoint_link_issues(row: dict[str, str], service_endpoints: dict[str, endpoints.ServiceEndpoint]) -> list[str]:
    service_id = row["id"]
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
    settings_js = read(WORKBENCH_UI / "settings.js")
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
    components = read(WORKBENCH_UI / "components.js")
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
    components = read(WORKBENCH_UI / "components.js")
    app_js = read(WORKBENCH_UI / "app.js")
    settings_js = read(WORKBENCH_UI / "settings.js")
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
    components = read(WORKBENCH_UI / "components.js")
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
        module_source = read(project_cfg.BASE_DIR / "scripts" / "launchers" / "coding_agent" / name)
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
    components_js = read(WORKBENCH_UI / "components.js")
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
    settings_js = read(WORKBENCH_UI / "settings.js")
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
    components = read(WORKBENCH_UI / "components.js")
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
    settings = read(WORKBENCH_UI / "settings.js")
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
