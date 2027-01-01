"""Check front-end wiring, settings and workbench backend group ownership."""

import ast
import os
import re
from collections.abc import Iterable
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.checks.workbench.ui_contract import relative_path as _relative
from scripts.shared.file_sets import files_under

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
LITERAL = re.compile(r"(['\"`])((?:\\.|(?!\1).)*)\1")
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
ROUTE_PATH = re.compile(r"""["'`]/(?:language-practice|fullstacktest|compare-tts|\?ui=llama)""")
DATA_VIEW_ATTR = re.compile(r"\bdata-view\s*=")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def frontend_files() -> list[Path]:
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
        candidates += [(_join(base, segments), line_at(text, match.start())) for segments in expansions]
    return candidates


def _html_target_resolves(path: Path, target: str) -> bool:
    """The page is served at a shallow URL (/fullstacktest/, /language-practice/), so its relative references are.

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
            issues.append(f"{_relative(path)}:{line_at(text, match.start())}: missing asset {target}")
    return issues


def path_issues() -> list[str]:
    issues = []
    for path in frontend_files():
        text = read(path)
        if path.suffix == ".html":
            issues += _html_asset_issues(path, text)
            continue
        for candidate, number in _path_candidates(text, path.parent):
            if not candidate.exists():
                issues.append(f"{_relative(path)}:{number}: missing asset {_relative(candidate)}")
    return issues


def dom_id_issues() -> list[str]:
    issues = []
    for path in frontend_files():
        if path.suffix != ".html":
            continue
        text = read(path)
        defined = set(HTML_ID.findall(text))
        for block_match in INLINE_SCRIPT.finditer(text):
            block = block_match.group(1)
            for dom_match in DOM_REF.finditer(block):
                name, selector = dom_match.groups()
                reference = name or selector
                if reference and reference not in defined:
                    number = line_at(text, block_match.start(1) + dom_match.start())
                    issues.append(f"{_relative(path)}:{number}: unknown element id '{reference}'")
    return issues


def literal_keys(text: str) -> tuple[set[str], bool]:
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


def _source_lines(paths: list[Path]) -> Iterable[tuple[Path, str, int, str]]:
    for path in paths:
        relative = _relative(path)
        for number, line in enumerate(read(path).splitlines(), start=1):
            yield path, relative, number, line


def literal_issues(paths: list[Path], owners: dict[str, str]) -> list[str]:
    """Backend-owned literals, raw API paths and HTML view tabs copied into workbench UI files."""
    found: list[str] = []
    for path, relative, number, line in _source_lines(paths):
        for token, owner in owners.items():
            if token in line:
                found.append(f"{relative}:{number}: hardcoded backend value {token!r} ({owner}); fetch it from the API")
        if path.name != "api.js" and API_PATH.search(line):
            found.append(f"{relative}:{number}: API path outside api.js")
        if path.name != "api.js" and ROUTE_PATH.search(line):
            found.append(f"{relative}:{number}: UI route outside /api/ui metadata")
        if path.name == "index.html" and DATA_VIEW_ATTR.search(line):
            found.append(f"{relative}:{number}: view tabs are rendered from app.js")
    return found


def label_literal_issues(paths: list[Path], labels: dict[str, str]) -> list[str]:
    """Backend display labels copied as exact frontend string literals instead of read from metadata."""
    found: list[str] = []
    for _path, relative, number, line in _source_lines(paths):
        for match in LITERAL.finditer(line):
            owner = labels.get(match.group(2))
            if owner:
                label = match.group(2)
                found.append(
                    f"{relative}:{number}: hardcoded backend label {label!r} ({owner}); render it from the API"
                )
    return found
