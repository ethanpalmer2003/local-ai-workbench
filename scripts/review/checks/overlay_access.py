"""Only the overlay module resolves local input paths. A direct read anywhere else fails the gate.

the check names the patterns it looks for, and the
overlay test sets the variables on purpose
"""

import ast
import json
import re
from functools import cache
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.comfyui.workflow_overrides import PLACEHOLDER_IMAGE
from scripts.review.core.sources import check_parser, check_targets
from scripts.shared.file_sets import read_text, tracked_files
from scripts.shared.section_output import emit_findings

OWNER = "scripts/config/local_overlay.py"
DECLARES_PATHS = "scripts/config/project_config.py"
SELF_REFERENTIAL = {
    OWNER,
    "scripts/review/checks/overlay_access.py",
    "scripts/tests/cases/review/checks/test_overlay_access.py",
    "scripts/tests/cases/shared/tools/test_local_overlay.py",
}
TEXT_SUFFIXES = frozenset({".bat", ".sh", ".yaml", ".yml", ".toml", ".ini", ".js", ".cjs", ".ts", ".txt", ".kcpps"})


def _owner_aliases(tree: ast.Module) -> set[str]:
    """Local names the owner uses for project_config."""
    aliases = {"project_cfg"}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "scripts.config":
            aliases.update(alias.asname or alias.name for alias in node.names if alias.name == "project_config")
        elif isinstance(node, ast.Import):
            aliases.update(
                alias.asname or alias.name.rsplit(".", 1)[-1]
                for alias in node.names
                if alias.name == "scripts.config.project_config"
            )
    return aliases


def _env_name(node: ast.AST) -> str | None:
    """Environment variable name read by one overlay owner AST node, if any."""
    if isinstance(node, ast.Call) and node.args:
        function = ast.unparse(node.func)
        if function in {"os.environ.get", "environ.get", "os.environ.setdefault", "environ.setdefault", "os.getenv"}:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                return first.value
    elif isinstance(node, ast.Subscript) and ast.unparse(node.value) in {"os.environ", "environ"}:
        key = node.slice
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            return key.value
    return None


def _owner_terms_from_text(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Overlay environment variables and project path attributes read by the owner source."""
    tree = ast.parse(text)
    aliases = _owner_aliases(tree)
    env: set[str] = set()
    attributes: set[str] = set()
    for node in ast.walk(tree):
        name = _env_name(node)
        if name is not None:
            env.add(name)
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id in aliases
            and node.attr.isupper()
        ):
            attributes.add(node.attr)
    return tuple(sorted(env)), tuple(f".{name}" for name in sorted(attributes))


@cache
def _owner_terms() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Overlay environment variables and project path attributes read by local_overlay."""
    return _owner_terms_from_text((project_cfg.BASE_DIR / OWNER).read_text(encoding="utf-8"))


def _workflow_files(paths: list[str]) -> list[str]:
    """Tracked ComfyUI workflow JSON in a changed set. The audit scans these beside Python."""
    return [path for path in paths if path.startswith("scripts/config/comfyui/") and path.endswith(".json")]


def targets(python_files: list[str], changed: list[str]) -> list[str]:
    return [
        *python_files,
        *_workflow_files(changed),
        *(p for p in changed if Path(p).suffix in TEXT_SUFFIXES or p.endswith(".jinja")),
    ]


def _workflow_issues(base: Path, path: str) -> list[str]:
    """A tracked workflow naming local inputs or prompts fails. The overlay supplies both at sync time."""
    try:
        saved = json.loads((base / path).read_text(encoding="utf-8", errors="ignore"))
        if not isinstance(saved, dict):
            raise ValueError("Expected a JSON object")
    except (OSError, ValueError):
        return []
    found = []
    for node in saved.get("nodes") or []:
        named = node.get("widgets_values_named") or {}
        if node.get("type") == "LoadImage":
            positional = node.get("widgets_values") or []
            placed = positional[0] if isinstance(positional, list) and positional else ""
            for image in {named.get("image") or "", placed if isinstance(placed, str) else ""}:
                if image and image != PLACEHOLDER_IMAGE:
                    found.append(f"{path}: names local input image {image!r}. Use the placeholder instead")
        if str(node.get("type")).endswith("TextEncode") and named.get("text"):
            found.append(f"{path}: names a real prompt. Keep the text empty and set video.prompt in the overlay")
    return found


def _env_read_issues(base: Path, path: str, quoted_only: bool) -> list[str]:
    env_reads, attribute_reads = _owner_terms()
    text = (base / path).read_text(encoding="utf-8", errors="ignore")
    found = []
    for name in env_reads:
        hit = (f'"{name}"' in text or f"'{name}'" in text) if quoted_only else (name in text)
        if hit:
            found.append(f"{path}: reads {name}. Call local_overlay instead")
    for attribute in attribute_reads:
        if attribute in text:
            found.append(f"{path}: reads {attribute} directly. Call local_overlay instead")
    return found


def _prompt_literal_issues(base: Path, path: str) -> list[str]:
    """A shipped prompt default must derive from the overlay, never a tracked literal. Tests are exempt."""
    if not path.startswith(("scripts/launchers/", "scripts/config/")):
        return []
    try:
        tree = ast.parse(read_text(base / path))
    except (OSError, SyntaxError):
        return []
    assignments = [node for node in ast.walk(tree) if isinstance(node, (ast.Assign, ast.AnnAssign))]
    found = []
    for node in assignments:
        value = node.value
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            name = (
                target.attr if isinstance(target, ast.Attribute) else target.id if isinstance(target, ast.Name) else ""
            )
            lowered = name.lower()
            if (
                lowered == "prompt"
                or lowered.endswith("_prompt")
                or lowered == "instruction"
                or lowered.endswith("_instruction")
            ):
                found.append(
                    f"{path}:{node.lineno}: prompt default is a tracked literal. Derive it from the overlay instead"
                )
    return found


def _jinja_prompt_issues(base: Path, path: str) -> list[str]:
    text = (base / path).read_text(encoding="utf-8", errors="ignore")
    match = re.search(r"default_system_message\s*=\s*'([^']*)'", text)
    if match and match.group(1):
        return [f"{path}: names a default system prompt. Keep it empty and let the overlay supply it"]
    return []


def _issues(root: Path | None = None, paths: list[Path] | None = None) -> list[str]:
    """Tracked modules that resolve an overlay path without going through the owner module."""
    base = root or project_cfg.BASE_DIR
    found = []
    for entry in paths if paths is not None else tracked_files():
        path = entry.as_posix() if not entry.is_absolute() else entry.relative_to(base).as_posix()
        if path.startswith("scripts/config/comfyui/") and path.endswith(".json"):
            found.extend(_workflow_issues(base, path))
            continue
        if path in SELF_REFERENTIAL or path == DECLARES_PATHS:
            continue
        if path.endswith(".jinja"):
            found.extend(_jinja_prompt_issues(base, path))
            continue
        if Path(path).suffix in TEXT_SUFFIXES:
            found.extend(_env_read_issues(base, path, quoted_only=False))
            continue
        if not path.startswith("scripts/") or not path.endswith(".py"):
            continue
        found.extend(_env_read_issues(base, path, quoted_only=True))
        found.extend(_prompt_literal_issues(base, path))
    return found


def main(argv: list[str] | None = None) -> int:
    args = check_parser(__doc__ or "").parse_args(argv)
    found = _issues(paths=check_targets(args.paths, (".py", ".json", ".jinja", *TEXT_SUFFIXES)) if args.paths else None)
    emit_findings(found)
    if not found:
        print("[OK] Overlay paths resolve in one module")
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main())
