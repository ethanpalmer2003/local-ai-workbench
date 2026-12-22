"""Check front-end wiring: HTML/JS asset paths, DOM ids, launcher settings keys and workbench data."""

import ast
import os
import re
from collections.abc import Iterable
from pathlib import Path

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.launchers.speech.asr.shared import stages
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog
from scripts.launchers.workbench import api as workbench_api
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.file_sets import files_under
from scripts.shared.section_output import emit_findings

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
    """The page is served at a shallow URL (/test/, /practice/), so its relative references are.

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
        if isinstance(value, str):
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
    _add_values(owners, (item for item in stages.COMBINATIONS if item != "video"), "stages.COMBINATIONS")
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


def _workbench_data_issues() -> list[str]:
    """Workbench UI data comes from the backend API, not repeated literals."""
    files = [path for path in _frontend_files() if path.is_relative_to(WORKBENCH_UI)]
    return _literal_issues(files, _backend_owned_literals())


def main() -> int:
    issues = _path_issues() + _dom_id_issues() + _settings_issues() + _workbench_data_issues()
    emit_findings(issues[:MAX_REPORTED])
    if len(issues) > MAX_REPORTED:
        print(f"[WARN] {len(issues) - MAX_REPORTED} further issues; output bounded at {MAX_REPORTED}")
    print(f"[{'FAIL' if issues else 'OK'}] Front-end wiring: {len(_frontend_files())} files, {len(issues)} issues")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
