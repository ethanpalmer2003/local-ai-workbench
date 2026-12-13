"""Only the overlay module resolves local input paths. A direct read anywhere else fails the gate."""

import argparse
import ast
import json
import re
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.comfyui.workflow_overrides import PLACEHOLDER_IMAGE
from scripts.review.registries.sources import check_targets
from scripts.review.section_output import emit_findings
from scripts.shared.file_sets import read_text, tracked_files

OWNER = "scripts/config/local_overlay.py"
DECLARES_PATHS = "scripts/config/project_config.py"
# the check names the patterns it looks for, and the overlay test sets the variables on purpose
SELF_REFERENTIAL = {
    OWNER,
    "scripts/review/checks/overlay_access.py",
    "scripts/tests/cases/review/checks/test_overlay_access.py",
    "scripts/tests/cases/shared/tools/test_local_overlay.py",
}
TEXT_SUFFIXES = frozenset({".bat", ".sh", ".yaml", ".yml", ".toml", ".ini", ".js", ".cjs", ".ts", ".txt", ".kcpps"})
ENV_READS = ("AI_LOCAL_OVERLAY_DIR", "AI_VOICES_DIR")
ATTRIBUTE_READS = (".LOCAL_OVERLAY_DIR", ".VOICES_DIR")


def workflow_files(paths: list[str]) -> list[str]:
    """Tracked ComfyUI workflow JSON in a changed set. The audit scans these beside Python."""
    return [path for path in paths if path.startswith("scripts/config/comfyui/") and path.endswith(".json")]


def targets(python_files: list[str], changed: list[str]) -> list[str]:
    return [
        *python_files,
        *workflow_files(changed),
        *(p for p in changed if Path(p).suffix in TEXT_SUFFIXES or p.endswith(".jinja")),
    ]


def _workflow_issues(base: Path, path: str) -> list[str]:
    """A tracked workflow naming local inputs or prompts fails. The overlay supplies both at sync time."""
    try:
        saved = json.loads((base / path).read_text(encoding="utf-8", errors="ignore"))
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
    text = (base / path).read_text(encoding="utf-8", errors="ignore")
    found = []
    for name in ENV_READS:
        hit = (f'"{name}"' in text or f"'{name}'" in text) if quoted_only else (name in text)
        if hit:
            found.append(f"{path}: reads {name}. Call local_overlay instead")
    for attribute in ATTRIBUTE_READS:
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


def issues(root: Path | None = None, paths: list[Path] | None = None) -> list[str]:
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="files to check (default: every maintained Python file)")
    args = parser.parse_args(argv)
    found = issues(paths=check_targets(args.paths, (".py", ".json", ".jinja", *TEXT_SUFFIXES)) if args.paths else None)
    emit_findings(found)
    if not found:
        print("[OK] Overlay paths resolve in one module")
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main())
