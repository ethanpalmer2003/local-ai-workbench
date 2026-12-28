"""Check front-end wiring, settings and workbench backend group ownership."""

import ast
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from urllib.parse import urlsplit

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.download.frameworks.framework_catalog import active_harness_ids
from scripts.launchers import coding_local
from scripts.launchers.shared.services import service_lifecycle
from scripts.launchers.speech.asr.shared import practice_runtime, stages
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog
from scripts.launchers.workbench import api as workbench_api
from scripts.launchers.workbench import harness_defs, ui_links
from scripts.review.checks import ui_contract
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.file_sets import files_under
from scripts.shared.section_output import emit_capped

EXCLUDED = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    "state",
    "output",
    "old",
    "retired",
    "comfyui-archive",
    "frameworks",
    "data",
    "trash",
}
SUFFIXES = frozenset({".js", ".cjs", ".html"})

SCRIPT_ATTR = re.compile(r"<(?:script|link)\b[^>]*?\b(?:src|href)\s*=\s*[\"']([^\"']+)[\"']", re.I)
INLINE_SCRIPT = re.compile(r"<script>([\s\S]*?)</script>", re.I)
HTML_ID = re.compile(r"\bid\s*=\s*[\"']([^\"']+)[\"']")
DOM_REF = re.compile(r"getElementById\(\s*[\"']([^\"']+)[\"']|querySelector\(\s*[\"']#([\w-]+)")
BASE_ASSIGN = re.compile(
    r"(?:const|let|var)\s+(\w+)\s*=\s*path\.(?:join|resolve)\(\s*(__dirname|\w+)\s*"
    r"((?:\s*,\s*[\"'][^\"']*[\"'])*)\s*\)"
)
PATH_CALL = re.compile(r"path\.(?:join|resolve)\(([^()]*)\)")
FOR_LOOP = re.compile(r"for\s*\(\s*const\s+(\w+)\s+of\s*\[([^\]]*)\]\s*\)")
STRING = re.compile(r"[\"']([^\"']*)[\"']")
SETTINGS_READ = re.compile(r"\bsettings\.(\w+)")
SETTINGS_OPTIONAL = re.compile(r"\bsettings\.(\w+)\s*(?:\|\||\?\?)")

SETTINGS_CONTRACTS = (
    (
        "scripts/launchers/koboldcpp/kobold_lite.py",
        "koboldAudioSettings",
        ("scripts/launchers/koboldcpp/kobold_streaming.js", "scripts/launchers/koboldcpp/kobold_audio.js"),
        "scripts/tests/cases/koboldcpp/kobold_streaming.cjs",
    ),
)
WORKBENCH_UI = project_cfg.component("workbench").launcher_dir / "ui"
API_PATH = re.compile(r"""["'`]/(?:api|gateway)/""")
ROUTE_PATH = re.compile(r"""["'`]/(?:practice|test/|\?ui=llama)""")
DATA_VIEW_ATTR = re.compile(r"\bdata-view\s*=")


def _relative(path: Path) -> str:
    try:
        return path.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return str(path)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _frontend_files() -> list[Path]:
    return sorted(files_under(project_cfg.SCRIPTS_DIR, SUFFIXES, EXCLUDED))


def _join(base: Path, segments: list[str]) -> Path:
    value = str(base)
    for segment in segments:
        value = os.path.normpath(os.path.join(value, segment))
    return Path(value)


def _bases(text: str, directory: Path) -> dict[str, Path]:
    bases: dict[str, Path] = {"__dirname": directory}
    changed = True
    while changed:
        changed = False
        for match in BASE_ASSIGN.finditer(text):
            name, source, rest = match.groups()
            if name in bases or source not in bases:
                continue
            bases[name] = _join(bases[source], STRING.findall(rest))
            changed = True
    return bases


def _loop_variables(text: str) -> dict[str, list[str]]:
    return {match.group(1): STRING.findall(match.group(2)) for match in FOR_LOOP.finditer(text)}


def _path_candidates(text: str, directory: Path) -> list[tuple[Path, int]]:
    bases, loops = _bases(text, directory), _loop_variables(text)
    candidates = []
    for match in PATH_CALL.finditer(text):
        parts = [part.strip() for part in match.group(1).split(",")]
        if not parts:
            continue
        base = bases.get(parts[0])
        if base is None:
            continue
        expansions: list[list[str]] | None = [[]]
        for part in parts[1:]:
            if not part:
                continue
            literals = STRING.findall(part)
            if not literals:
                if part not in loops:
                    expansions = None
                    break
                literals = loops[part]
            expansions = [prefix + [literal] for prefix in (expansions or []) for literal in literals]
        if expansions is None:
            continue
        candidates += [(_join(base, segments), _line_at(text, match.start())) for segments in expansions]
    return candidates


def _html_target_resolves(path: Path, target: str) -> bool:
    """The page is served at a shallow URL (/fullstacktest/, /practice/), so its relative references are.

    resolved by the proxy, not next to the file. Accept a file-relative hit, or the same path
    once its leading "../" segments (clamped at the server root) are stripped.
    """
    if _join(path.parent, [target.replace("/", os.sep)]).is_file():
        return True
    rest = target
    while rest.startswith("../"):
        rest = rest[3:]
    return any((root / rest).is_file() for root in (project_cfg.BASE_DIR, project_cfg.SCRIPTS_DIR))


def _html_asset_issues(path: Path, text: str) -> list[str]:
    issues = []
    for match in SCRIPT_ATTR.finditer(text):
        target = match.group(1)
        if target.startswith(("http:", "https:", "//", "/", "#", "data:")) or "${" in target or "{{" in target:
            continue
        if not _html_target_resolves(path, target):
            issues.append(f"{_relative(path)}:{_line_at(text, match.start())}: missing asset {target}")
    return issues


def _path_issues() -> list[str]:
    issues = []
    for path in _frontend_files():
        text = _read(path)
        if path.suffix == ".html":
            issues += _html_asset_issues(path, text)
            continue
        for candidate, number in _path_candidates(text, path.parent):
            if not candidate.exists():
                issues.append(f"{_relative(path)}:{number}: missing asset {_relative(candidate)}")
    return issues


def _dom_id_issues() -> list[str]:
    issues = []
    for path in _frontend_files():
        if path.suffix != ".html":
            continue
        text = _read(path)
        defined = set(HTML_ID.findall(text))
        for block_match in INLINE_SCRIPT.finditer(text):
            block = block_match.group(1)
            for dom_match in DOM_REF.finditer(block):
                name, selector = dom_match.groups()
                reference = name or selector
                if reference and reference not in defined:
                    number = _line_at(text, block_match.start(1) + dom_match.start())
                    issues.append(f"{_relative(path)}:{number}: unknown element id '{reference}'")
    return issues


def _literal_keys(text: str) -> tuple[set[str], bool]:
    """Top-level keys of the first `json.dumps({...})` in this source, and whether it expands a mapping.

    Parsed as a tree, so a nested dict does not cut the block short the way a `.*?}` match would.
    """
    keys: set[str] = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return keys, False
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and ast.unparse(node.func) == "json.dumps" and node.args):
            continue
        argument = node.args[0]
        if not isinstance(argument, ast.Dict):
            continue
        expands = False
        for key in argument.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                keys.add(key.value)
            elif key is None:
                expands = True
        return keys, expands
    return keys, False


def _emitted_keys(launcher: str) -> set[str]:
    """Keys of the settings object the launcher emits, plus the keys of a `**` expansion."""
    keys, expands = _literal_keys(_read(project_cfg.BASE_DIR / launcher))
    if expands:
        keys |= set(audiocpp_catalog.streaming_defaults(speech_cfg.AUDIOCPP_SERVICE))
    return keys


def _fixture_keys(path: Path, name: str) -> set[str]:
    text = _read(path)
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
            text = _read(project_cfg.BASE_DIR / relative)
            for match in SETTINGS_READ.finditer(text):
                reads.add(match.group(1))
                read_at.setdefault(match.group(1), (relative, _line_at(text, match.start())))
            optional |= set(SETTINGS_OPTIONAL.findall(text))
        for key in sorted(reads - _emitted_keys(launcher)):
            where, number = read_at[key]
            issues.append(f"{where}:{number}: '{name}.{key}' is read but never emitted")
        fixture = project_cfg.BASE_DIR / fixture_path
        fixture_text = _read(fixture)
        block = re.search(rf"{name}\s*:\s*\{{", fixture_text)
        for key in sorted((reads - optional) - _fixture_keys(fixture, name)):
            place = f"{_relative(fixture)}:{_line_at(fixture_text, block.start())}" if block else _relative(fixture)
            issues.append(f"{place}: '{name}.{key}' is read by the script but not provided")
    return issues


def _add_values(owners: dict[str, str], values: Iterable[str], label: str) -> None:
    for value in values:
        owners[value] = label


def _add_fields(owners: dict[str, str], mapping: dict[str, object], fields: tuple[str, ...], label: str) -> None:
    for field in fields:
        value = mapping.get(field)
        if isinstance(value, str) and value:
            owners[value] = label


def _metadata_literals(metadata: dict[str, object]) -> dict[str, str]:
    owners: dict[str, str] = {}
    stage_rows = metadata.get("stages")
    if isinstance(stage_rows, list):
        for row in stage_rows:
            if isinstance(row, dict):
                _add_fields(owners, row, ("model", "framework"), "workbench /api/ui metadata")
    coding = metadata.get("coding")
    if isinstance(coding, dict):
        _add_fields(owners, coding, ("model", "framework"), "workbench /api/ui metadata")
    routes = metadata.get("routes")
    if isinstance(routes, dict):
        _add_values(owners, (value for value in routes.values() if isinstance(value, str)), "workbench routes")
    return owners


def _backend_owned_literals() -> dict[str, str]:
    """Backend-owned data values the workbench UI must fetch over the API instead of copying."""
    owners: dict[str, str] = {}
    _add_values(owners, (item for item in stages.COMBINATIONS if item not in stages.STAGES), "stages.COMBINATIONS")
    owners.update(_metadata_literals(workbench_api.ui_metadata()))
    for commands in workbench_api.VIEW_COMMANDS.values():
        _add_values(owners, commands, "workbench view commands")
    _add_values(owners, workbench_api.SERVICE_BATS.values(), "workbench service commands")
    for service_id in workbench_api.SERVICE_ENDPOINTS:
        _add_values(owners, (service_id,), f"service endpoint {service_id}")
    for link in workbench_api.GATEWAY_LINKS.values():
        _add_values(owners, (link["label"], link["href"]), "workbench gateway links")
    _add_values(owners, (model.label for model in model_cfg.MODELS), "model catalog")
    _add_values(owners, (model.label.split("/", 1)[-1] for model in model_cfg.MODELS), "model catalog short name")
    return owners


def _literal_issues(paths: list[Path], owners: dict[str, str]) -> list[str]:
    """Backend-owned literals, raw API paths and HTML view tabs copied into workbench UI files."""
    found: list[str] = []
    for path in paths:
        relative = _relative(path)
        for number, line in enumerate(_read(path).splitlines(), start=1):
            for token, owner in owners.items():
                if token in line:
                    found.append(
                        f"{relative}:{number}: hardcoded backend value {token!r} ({owner}); fetch it from the API"
                    )
            if path.name != "api.js" and API_PATH.search(line):
                found.append(f"{relative}:{number}: API path outside api.js")
            if path.name != "api.js" and ROUTE_PATH.search(line):
                found.append(f"{relative}:{number}: UI route outside /api/ui metadata")
            if path.name == "index.html" and DATA_VIEW_ATTR.search(line):
                found.append(f"{relative}:{number}: view tabs are rendered from app.js")
    return found


def _workbench_shell_files() -> list[Path]:
    """Workbench shell JS/HTML, excluding the public speech workspace and browser libraries."""
    hosted = (WORKBENCH_UI / "speech", WORKBENCH_UI / "shared")
    return [
        path
        for path in _frontend_files()
        if path.is_relative_to(WORKBENCH_UI) and not any(path.is_relative_to(folder) for folder in hosted)
    ]


def _workbench_data_issues() -> list[str]:
    """Workbench shell UI data comes from the backend API, not repeated literals."""
    return _literal_issues(_workbench_shell_files(), _backend_owned_literals())


def _workbench_service_issues() -> list[str]:
    """Service categories come from the default framework map, not the workbench endpoint table."""
    issues: list[str] = []
    fields = getattr(workbench_api.ServiceEndpoint, "__dataclass_fields__", {})
    if "category" in fields:
        issues.append("workbench ServiceEndpoint owns categories; derive them from DEFAULT_FRAMEWORKS")
    defaults = set(DEFAULT_FRAMEWORKS.values())
    if set(workbench_api.SERVICE_ENDPOINTS) != defaults:
        issues.append(
            f"workbench service endpoints {sorted(workbench_api.SERVICE_ENDPOINTS)} do not match "
            f"default frameworks {sorted(defaults)}"
        )
    for service_id in workbench_api.SERVICE_ENDPOINTS:
        categories = workbench_api.service_categories(service_id)
        if not categories:
            issues.append(f"workbench service {service_id} has no default category")
        elif any(DEFAULT_FRAMEWORKS.get(category) != service_id for category in categories):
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
        issues.append(f"workbench stage {stage!r} title is not the backend title")
    expected_control = "select" if stage in service_lifecycle.SELECT_STAGES else "model"
    if row.get("control") != expected_control:
        issues.append(f"workbench stage {stage!r} control is not the backend control")
    return issues


def _stage_html_issues() -> list[str]:
    """Static stage tabs and modes in index.html bypass backend metadata."""
    index_html = _read(WORKBENCH_UI / "index.html")
    issues: list[str] = []
    if re.search(r"\bdata-stage\s*=", index_html):
        issues.append("workbench index.html hardcodes stage tabs; render them from backend metadata")
    if "<option" in index_html:
        issues.append("workbench index.html hardcodes stage options; render them from backend metadata")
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
    return issues + _stage_html_issues()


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
    app_js = _read(WORKBENCH_UI / "app.js")
    match = re.search(r"const RENDERERS = \{([^}]*)\}", app_js)
    renderers = set(re.findall(r"(\w+)\s*:", match.group(1))) if match else set()
    if renderers != set(ids):
        issues.append(f"workbench renderers {sorted(renderers)} do not match backend views {sorted(ids)}")
    if "const VIEWS =" in app_js:
        issues.append("workbench app.js declares its own VIEWS; render tabs from /api/ui views")
    return issues


SURFACE_SEPARATORS = re.compile(r"[^a-z0-9]+")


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
        if _canonical_surface_name(label) != _canonical_surface_name(view_id):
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
    routes: Mapping[str, object], link_rows: Mapping[str, Mapping[str, object]], service_ids: set[str]
) -> list[str]:
    issues: list[str] = []
    for key in routes:
        if key not in link_rows and key not in service_ids:
            issues.append(f"workbench route key {key!r} has no Links row")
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
        if row is None or row.get("label") != label:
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
        + _route_key_issues(routes, link_rows, service_ids)
        + _view_link_issues(view_labels, routes, link_rows)
    )


def _workbench_naming_issues(metadata: dict[str, object]) -> list[str]:
    views = metadata.get("views")
    routes = metadata.get("routes")
    link_rows = workbench_api.ui_links()
    links, services = link_rows.get("workbench", []), link_rows.get("services", [])
    if not isinstance(views, list) or not isinstance(routes, dict) or not isinstance(links, list):
        return ["workbench naming audit needs views, routes and Links rows"]
    typed_views = [row for row in views if isinstance(row, dict)]
    typed_links = [row for row in links if isinstance(row, dict)]
    typed_services = [row for row in services if isinstance(row, dict)] if isinstance(services, list) else []
    return _surface_naming_issues(typed_views, routes, typed_links, typed_services)


def _workbench_link_issues() -> list[str]:
    """The Links tab framework rows must be default frameworks."""
    defaults = set(DEFAULT_FRAMEWORKS.values())
    issues: list[str] = []
    for row in ui_links.ui_links().get("services", []):
        if not isinstance(row, dict):
            continue
        service_id = row.get("id")
        if service_id not in defaults and service_id != "openwebui":
            issues.append(f"workbench Links service {service_id!r} is not a default framework")
    return issues


def _endpoint_link_issues(row: dict[str, str], endpoints: dict[str, workbench_api.ServiceEndpoint]) -> list[str]:
    service_id = row["id"]
    if service_id == "openwebui":
        return []
    endpoint = endpoints.get(service_id)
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
    expected_gateway = workbench_api.gateway_href(service_id)
    if row["gateway"] != expected_gateway:
        issues.append(f"Links row {service_id!r} gateway must derive from its endpoint")
    return issues


def _workbench_endpoint_issues() -> list[str]:
    """Endpoints own ports, gateway exposure and URL rows. the Links tab only renders them."""
    endpoints = workbench_api.SERVICE_ENDPOINTS
    issues: list[str] = []
    for row in workbench_api.ui_links()["services"]:
        issues.extend(_endpoint_link_issues(row, endpoints))
    for service_id, link in workbench_api.GATEWAY_LINKS.items():
        expected = workbench_api.gateway_href(service_id)
        if not expected or link["href"] != expected:
            issues.append(f"gateway link for {service_id!r} must be its /gateway/<id>/ UI root")
    for service_id, endpoint in endpoints.items():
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
    html = _read(WORKBENCH_UI / "index.html")
    app_js = _read(WORKBENCH_UI / "app.js")
    api_js = _read(WORKBENCH_UI / "api.js")
    settings_js = _read(WORKBENCH_UI / "settings.js")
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


def _workbench_prose_issues() -> list[str]:
    """Workbench UI labels stay terse: no explanatory sentences in static literals."""
    issues: list[str] = []
    literal = re.compile(r"(['\"`])((?:\\.|(?!\1).)*)\1")
    for path in (*sorted(WORKBENCH_UI.rglob("*.js")), WORKBENCH_UI / "index.html"):
        source = _read(path)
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
    components = _read(WORKBENCH_UI / "components.js")
    for needle in ("defaultSort", "Default order:", "Sorted by", "Reset sorting"):
        if needle not in components:
            issues.append(f"workbench table component must keep {needle!r}")
    for path in sorted((WORKBENCH_UI / "views").glob("*.js")):
        source = path.read_text(encoding="utf-8")
        calls = len(re.findall(r"\btable\(", source))
        if calls and source.count("defaultSort") < calls:
            issues.append(f"{path.name} has a table call without defaultSort")
    styles = _read(WORKBENCH_UI / "styles.css")
    if not re.search(r"\.table-wrap\s*\{[^}]*width:\s*fit-content", styles):
        issues.append("workbench tables must shrink to their content: .table-wrap width fit-content")
    if not re.search(r"\btable\s*\{[^}]*width:\s*auto", styles):
        issues.append("workbench tables must shrink to their content: table width auto")
    return issues


def _workbench_measurement_issues() -> list[str]:
    """Real VRAM tables split on the backend default-framework flag, not UI framework lists."""
    issues: list[str] = []
    rows = workbench_api.measurement_rows(
        measurements=[
            {"model_id": "probe/default", "framework": DEFAULT_FRAMEWORKS["image"], "stage": "image"},
            {"model_id": "probe/other", "framework": "other-framework", "stage": "image"},
        ]
    )
    if [row.get("default") for row in rows] != [True, False]:
        issues.append("workbench measurement rows must flag default frameworks per stage")
    sections = workbench_api.ui_metadata().get("measurement_sections")
    if not isinstance(sections, list) or [row.get("id") for row in sections if isinstance(row, dict)] != [
        "default_framework_default_model",
        "default_framework_other_model",
        "other_framework_default_model",
        "no_defaults",
    ]:
        issues.append("workbench measurement_sections must define the four default matrices")
    source = _read(WORKBENCH_UI / "views" / "models.js")
    if "measurement_sections" not in source or "section.id" not in source or "row.section" not in source:
        issues.append("models view must render VRAM tables from backend measurement sections")
    return issues


def _evidence_filter_group_issues(group: object) -> tuple[list[str], set[str]]:
    if not isinstance(group, dict) or not isinstance(group.get("id"), str):
        return ["workbench evidence filter group needs an id"], set()
    options = group.get("options")
    if not isinstance(options, list) or not options:
        return [f"workbench evidence filter {group['id']!r} has no options"], set()
    option_ids = {option.get("id") for option in options if isinstance(option, dict)}
    sources = {str(option.get("source")) for option in options if isinstance(option, dict)}
    defaults = group.get("defaults")
    issues: list[str] = []
    if not isinstance(defaults, list) or any(value not in option_ids for value in defaults):
        issues.append(f"workbench evidence filter {group['id']!r} has invalid defaults")
    return issues, sources


def _workbench_evidence_issues() -> list[str]:
    """Evidence filters are backend-owned toggle groups with run content and media tags."""
    issues: list[str] = []
    filters = workbench_api.ui_metadata().get("evidence_filters")
    if not isinstance(filters, list) or not filters:
        return ["workbench /api/ui metadata has no evidence_filters"]
    sources: set[str] = set()
    for group in filters:
        group_issues, group_sources = _evidence_filter_group_issues(group)
        issues.extend(group_issues)
        sources.update(group_sources)
    if not {"runs", "logs"} <= sources:
        issues.append("workbench evidence filters must cover run and log sources")
    annotations = getattr(workbench_api.RunRow, "__annotations__", {})
    for field in ("content_type", "media_types"):
        if field not in annotations:
            issues.append(f"workbench run rows must expose {field}")
    source = _read(WORKBENCH_UI / "views" / "evidence.js")
    if "evidence_filters" not in source or "aria-pressed" not in source:
        issues.append("evidence view must render backend filter toggles")
    if "<select" in source or "Benchmark and test evidence" in source:
        issues.append("evidence view must use filter toggles instead of a selector or split run card")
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
    source = _read(project_cfg.component("workbench").launcher_dir / "harnesses.py")
    if "strata_pi" in source:
        issues.append("workbench harnesses must not hardcode strata_pi for local routes")
    if "coding_local" not in source:
        issues.append("workbench harnesses must route local starts through coding_local")
    for name in ("pi_web.py", "opencode.py"):
        module_source = _read(project_cfg.BASE_DIR / "scripts" / "launchers" / "coding_agent" / name)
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
    """The global memory unit choice is backend metadata plus one shared formatter."""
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
    if 'id="ram-memory"' not in html or "status.ram" not in app_js or "gpu.total_mb" not in app_js:
        issues.append("workbench header must report GPU and RAM totals from /api/status")
    return issues


def _workbench_nonlocal_usage_issues(
    metadata: dict[str, object], api_js: str, server_source: str, view_source: str
) -> list[str]:
    """Nonlocal usage percentages come from the backend route, never view literals."""
    issues: list[str] = []
    if "/api/nonlocal-usage" not in api_js or "/api/nonlocal-usage" not in server_source:
        issues.append("nonlocal usage route must be served and called by the workbench")
    if "api.nonlocalUsage()" not in view_source:
        issues.append("nonlocal view must load percentages from /api/nonlocal-usage")
    providers_value = metadata.get("nonlocal_providers")
    provider_rows: list[dict[str, object]] = []
    if isinstance(providers_value, list):
        provider_rows = [dict(row) for row in providers_value if isinstance(row, dict)]
    issues.extend(_nonlocal_provider_literal_issues(view_source, provider_rows))
    return issues


def _workbench_usage_issues() -> list[str]:
    """Nonlocal key usage and the global memory unit toggle stay backend-driven."""
    metadata = workbench_api.ui_metadata()
    html = _read(WORKBENCH_UI / "index.html")
    app_js = _read(WORKBENCH_UI / "app.js")
    api_js = _read(WORKBENCH_UI / "api.js")
    components_js = _read(WORKBENCH_UI / "components.js")
    view_source = _read(WORKBENCH_UI / "views" / "nonlocal.js")
    server_source = _read(project_cfg.component("workbench").launcher_dir / "server.py")
    return [
        *_workbench_unit_toggle_issues(metadata, html, app_js, api_js, components_js),
        *_workbench_nonlocal_usage_issues(metadata, api_js, server_source, view_source),
    ]


def _settings_layout_issues(html: str, settings_js: str) -> list[str]:
    """Model settings opens from the first tab row as one embedded panel."""
    issues: list[str] = []
    before_tests = html.split('<nav id="testtabs"', 1)[0]
    if 'class="tab-row"' not in before_tests:
        issues.append("workbench settings need the first tab row wrapper")
    marker = 'class="tab-row"'
    row = before_tests.split(marker, 1)[1] if marker in before_tests else ""
    if 'id="model-settings-toggle"' not in row:
        issues.append("workbench first tab row needs model-settings-toggle")
    if 'id="speech-settings-toggle"' in before_tests:
        issues.append("speech settings is named model settings")
    if 'id="model-settings-panel"' not in html or 'id="model-settings-body"' not in html:
        issues.append("workbench needs the model settings embed panel")
    if "model-settings" not in settings_js or "modelsettings" not in settings_js:
        issues.append("settings.js must wire the model settings toggle and panel")
    return issues


def _workbench_settings_layout_issues() -> list[str]:
    """Settings controls sit in the first tab row instead of the workbench header."""
    html = _read(WORKBENCH_UI / "index.html")
    settings_js = _read(WORKBENCH_UI / "settings.js")
    return _settings_layout_issues(html, settings_js)


def _workbench_group_issues() -> list[str]:
    """Workbench tabs, endpoints, owners and harness routes must mirror backend ownership."""
    metadata = workbench_api.ui_metadata()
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
        *_workbench_prose_issues(),
        *_workbench_table_sort_issues(),
    ]


def main() -> int:
    issues = (
        _path_issues()
        + _dom_id_issues()
        + _settings_issues()
        + _workbench_data_issues()
        + _workbench_group_issues()
        + ui_contract.all_issues()
    )
    emit_capped(issues, MAX_REPORTED)
    print(f"[{'FAIL' if issues else 'OK'}] Front-end wiring: {len(_frontend_files())} files, {len(issues)} issues")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
