"""Only the overlay module resolves local input paths. A direct read anywhere else fails the gate."""

import argparse
import json
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.lists.sources import check_targets
from scripts.shared.file_sets import tracked_files

OWNER = "scripts/config/local_overlay.py"
DECLARES_PATHS = "scripts/config/project_config.py"
# the check names the patterns it looks for, and the overlay test sets the variables on purpose
SELF_REFERENTIAL = {
    OWNER,
    "scripts/review/checks/overlay_access.py",
    "scripts/tests/cases/review/checks/test_overlay_access.py",
    "scripts/tests/cases/shared/tools/test_local_overlay.py",
}
PLACEHOLDER_IMAGE = "input.png"
ENV_READS = ("AI_LOCAL_OVERLAY_DIR", "AI_VOICES_DIR")
ATTRIBUTE_READS = (".LOCAL_OVERLAY_DIR", ".VOICES_DIR")


def workflow_files(paths: list[str]) -> list[str]:
    """Tracked ComfyUI workflow JSON in a changed set. The audit scans these beside Python."""
    return [path for path in paths if path.startswith("scripts/config/comfyui/") and path.endswith(".json")]


def targets(python_files: list[str], changed: list[str]) -> list[str]:
    return [*python_files, *workflow_files(changed)]


def _workflow_image_issues(base: Path, path: str) -> list[str]:
    """A tracked workflow must not name a local input image. The overlay supplies it at sync time."""
    try:
        saved = json.loads((base / path).read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return []
    found = []
    for node in saved.get("nodes") or []:
        if node.get("type") != "LoadImage":
            continue
        named = node.get("widgets_values_named") or {}
        image = named.get("image") or ""
        if image and image != PLACEHOLDER_IMAGE:
            found.append(
                f"{path}: names local input image {image!r}. Keep the placeholder and set video.image in the overlay"
            )
    return found


def issues(root: Path | None = None, paths: list[Path] | None = None) -> list[str]:
    """Tracked modules that resolve an overlay path without going through the owner module."""
    base = root or project_cfg.BASE_DIR
    found = []
    for entry in paths if paths is not None else tracked_files():
        path = entry.as_posix() if not entry.is_absolute() else entry.relative_to(base).as_posix()
        if path.startswith("scripts/config/comfyui/") and path.endswith(".json"):
            found.extend(_workflow_image_issues(base, path))
            continue
        if not path.startswith("scripts/") or not path.endswith(".py"):
            continue
        if path in SELF_REFERENTIAL or path == DECLARES_PATHS:
            continue
        text = (base / path).read_text(encoding="utf-8", errors="ignore")
        for name in ENV_READS:
            if f'"{name}"' in text or f"'{name}'" in text:
                found.append(f"{path}: reads {name}; call local_overlay instead")
        for attribute in ATTRIBUTE_READS:
            if attribute in text:
                found.append(f"{path}: reads {attribute} directly; call local_overlay instead")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="files to check (default: every maintained Python file)")
    args = parser.parse_args(argv)
    found = issues(paths=check_targets(args.paths, (".py", ".json")))
    for issue in found:
        print(f"[FAIL] {issue}")
    if not found:
        print("[OK] Overlay paths resolve in one module")
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main())
