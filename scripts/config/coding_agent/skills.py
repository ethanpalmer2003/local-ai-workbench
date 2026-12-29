"""Copy the repository's skills into each harness's user skills directory.

Skills live once under ``.agents/skills/{custom,third-party}/<name>/SKILL.md``. OpenCode, Pi,
Goose and Codex read that tree natively. a harness that only looks one level deep (FreeHand) or
needs a user-level copy gets a flattened copy of each skill directory here.
"""

import json
import re
import shutil
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.io import atomic

SOURCE = project_cfg.AGENTS_SKILLS_DIR
MANIFEST = ".ai-skills.json"
_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---", re.DOTALL)
_NAME = re.compile(r"^name:\s*(.+?)\s*$", re.MULTILINE)
_VALID_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _skill_name(skill_file: Path) -> str:
    try:
        head = skill_file.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return skill_file.parent.name
    block = _FRONT_MATTER.match(head)
    if block:
        match = _NAME.search(block.group(1))
        if match:
            name = match.group(1).strip("\"'").strip()
            if _VALID_NAME.fullmatch(name):
                return name[:64]
    return skill_file.parent.name


def _folders() -> dict[str, Path]:
    """Map each skill name to its source directory, recursively under .agents/skills."""
    result: dict[str, Path] = {}
    if not SOURCE.is_dir():
        return result
    for skill_file in sorted(SOURCE.rglob("SKILL.md")):
        if not skill_file.is_file():
            continue
        relative = skill_file.relative_to(SOURCE)
        if relative.parts and relative.parts[0] == "old":
            continue
        folder = skill_file.parent
        name = _skill_name(skill_file)
        if name in result:
            relative = folder.relative_to(SOURCE).as_posix().replace("/", "-")
            name = f"{name}-{relative}"[:64]
        result[name] = folder
    return result


def sync(target: Path) -> list[str]:
    """Replace managed skill copies in *target* with the current repository skills."""
    target.mkdir(parents=True, exist_ok=True)
    manifest = target / MANIFEST
    previous: set[str] = set()
    if manifest.is_file():
        try:
            loaded = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            loaded = []
        if isinstance(loaded, list):
            previous = {str(item) for item in loaded}
    current = _folders()
    for name, source in current.items():
        destination = target / name
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(source, destination)
    for name in previous - set(current):
        stale = target / name
        if name and name not in (".", "..") and "/" not in name and "\\" not in name and stale.is_dir():
            shutil.rmtree(stale)
    atomic.write_text(manifest, json.dumps(sorted(current), indent=2) + "\n")
    return sorted(current)
