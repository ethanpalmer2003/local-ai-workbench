"""Reject option sprawl: one reader per setting and one default per value.

An option lives in one place. Environment variables and local-overlay keys are read at one site, so
every other consumer calls that owner instead of repeating the read and letting the two drift. In
config modules, two `DEFAULT_*` names that resolve to the same expression are a second default for
one pick. The default is the selection's initial value, not another setting.
"""

import ast
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import maintained_files
from scripts.shared.section_output import emit_findings

SYSTEM_ENV = frozenset(
    {
        "APPDATA",
        "COMSPEC",
        "HOME",
        "LD_LIBRARY_PATH",
        "LOCALAPPDATA",
        "PATH",
        "PYTHONPATH",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "TMPDIR",
        "USERPROFILE",
    }
)
CONFIG_ROOT = "scripts/config/"


class ReadSite(NamedTuple):
    """One literal option read: its kind, key, file and line."""

    kind: str
    key: str
    relative: str
    line: int


class DefaultSite(NamedTuple):
    """One config default assignment: its name, resolved expression, file and line."""

    name: str
    value: str
    relative: str
    line: int


def _relative(path: Path) -> str:
    try:
        return path.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return path.as_posix()


def _string_argument(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _first_string(call: ast.Call) -> str | None:
    return _string_argument(call.args[0]) if call.args else None


def _env_key(node: ast.AST) -> str | None:
    """Environment variable name read by an `os.environ` or `os.getenv` expression."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        owner = ast.unparse(node.func.value)
        if node.func.attr in {"get", "setdefault"} and owner in {"os.environ", "environ"}:
            return _first_string(node)
        if node.func.attr == "getenv" and owner == "os":
            return _first_string(node)
    if isinstance(node, ast.Subscript) and ast.unparse(node.value) in {"os.environ", "environ"}:
        return _string_argument(node.slice)
    return None


def _overlay_key(node: ast.AST) -> str | None:
    """Local-overlay key named by `local_overlay.setting(...)`."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
        return None
    if node.func.attr != "setting" or ast.unparse(node.func.value) != "local_overlay":
        return None
    return _first_string(node)


def option_reads(relative: str, text: str) -> list[ReadSite]:
    """Every option read in one source file, in source order."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    found: list[ReadSite] = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        env = _env_key(node)
        if env and env not in SYSTEM_ENV:
            found.append(ReadSite("env", env, relative, line))
            continue
        overlay = _overlay_key(node)
        if overlay:
            found.append(ReadSite("overlay", overlay, relative, line))
    return sorted(found, key=lambda site: (site.line, site.kind, site.key))


def _constants(tree: ast.Module) -> dict[str, ast.expr]:
    values: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.isupper():
                    values[target.id] = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id.isupper()
            and node.value is not None
        ):
            values[node.target.id] = node.value
    return values


def _resolved(expr: ast.expr, constants: dict[str, ast.expr], seen: set[str] | None = None) -> str:
    visited = set() if seen is None else seen
    while isinstance(expr, ast.Name) and expr.id in constants and expr.id not in visited:
        visited.add(expr.id)
        expr = constants[expr.id]
    return ast.unparse(expr)


def default_sites(relative: str, text: str) -> list[DefaultSite]:
    """Every top-level `DEFAULT_*` assignment with a simple alias resolved."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    constants = _constants(tree)
    found: list[DefaultSite] = []
    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if value is None:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id.startswith("DEFAULT_"):
                found.append(DefaultSite(target.id, _resolved(value, constants), relative, node.lineno))
    return found


def duplicate_reads(paths: list[Path]) -> list[str]:
    """Option keys read at more than one site, as one finding per duplicated key."""
    sites: dict[tuple[str, str], list[ReadSite]] = defaultdict(list)
    for path in paths:
        relative = _relative(path)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for site in option_reads(relative, text):
            sites[(site.kind, site.key)].append(site)
    found: list[str] = []
    for (kind, key), rows in sorted(sites.items()):
        if len(rows) < 2:
            continue
        places = ", ".join(f"{row.relative}:{row.line}" for row in rows)
        found.append(f"{kind} option {key!r} is read in {len(rows)} places: {places}; keep one reader")
    return found


def duplicate_defaults(paths: list[Path]) -> list[str]:
    """Two config `DEFAULT_*` names resolving to one expression, as one finding per value."""
    sites: dict[str, list[DefaultSite]] = defaultdict(list)
    for path in paths:
        relative = _relative(path)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for site in default_sites(relative, text):
            sites[site.value].append(site)
    found: list[str] = []
    for value, rows in sorted(sites.items()):
        if len(rows) < 2:
            continue
        names = ", ".join(f"{row.relative}:{row.line} {row.name}" for row in rows)
        found.append(f"defaults resolve to {value}: {names}; keep one default")
    return found


def _production_python() -> list[Path]:
    return [
        path for path in maintained_files() if path.suffix == ".py" and not _relative(path).startswith("scripts/tests/")
    ]


def scan(paths: list[Path] | None = None) -> list[str]:
    """Every option-sprawl finding across production Python, or the supplied paths."""
    files = _production_python() if paths is None else paths
    configs = [path for path in files if _relative(path).startswith(CONFIG_ROOT)]
    return [*duplicate_reads(files), *duplicate_defaults(configs)]


def main(argv: list[str] | None = None) -> int:
    """Check option ownership and defaults across the repository."""
    if argv:
        raise SystemExit("option sprawl takes no arguments")
    issues = scan()
    emit_findings(issues)
    if issues:
        print(f"[FAIL] Option sprawl: {len(issues)} finding(s); keep one reader and one default per option")
        return 1
    print("[OK] Option sprawl: one reader per option and one default per value")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
