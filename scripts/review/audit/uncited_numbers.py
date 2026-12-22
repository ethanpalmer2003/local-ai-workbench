"""Require measured numbers in component guides to cite their evidence run.

A measured bullet states what a run measured, so it names the run id. Tables are out of scope
because their rows carry their own citation columns.
"""

import re
from collections.abc import Callable
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.file_sets import maintained_files
from scripts.shared.section_output import emit_findings

MEASURED = re.compile(r"\d+\.\d+\s*(?:tok/s|MiB|GB|%|s\b|seconds?\b)|\d+\s*(?:tok/s|MiB|GB|%|seconds?\b)")
RUN_ID = re.compile(r"\b1\d{16,19}\b")
GUIDE_ROOTS = (project_cfg.CONFIG_DIR, project_cfg.SCRIPTS_DIR / "launchers")
GUIDE_NAMES = frozenset({"TUNING.md", "README.md"})


def _bullets(text: str) -> list[tuple[int, str]]:
    """Bullet units with their start line: a `- ` line plus its continuation lines.

    Tables are out of scope: their rows carry their own links column by column, and sweeping them
    in would flag every summary row that points at a guide instead of a run.
    """
    bullets: list[tuple[int, str]] = []
    current: list[str] = []
    start = 0
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("- "):
            if current:
                bullets.append((start, "\n".join(current)))
            current = [line]
            start = number
        elif current and line.strip() and not line.startswith(("|", "#")):
            current.append(line)
        elif current:
            bullets.append((start, "\n".join(current)))
            current = []
    if current:
        bullets.append((start, "\n".join(current)))
    return bullets


def _uncited_bullets(text: str) -> list[tuple[int, str]]:
    """Bullets stating a measured value with no run id, each with its start line."""
    found = []
    for number, bullet in _bullets(text):
        if MEASURED.search(bullet) and not RUN_ID.search(bullet):
            found.append((number, bullet.strip().splitlines()[0][:120] if bullet.strip() else ""))
    return [(number, line) for number, line in found if line]


def _guide_paths() -> list[Path]:
    """Every maintained component guide and README under config or launcher component roots."""
    paths = []
    for path in maintained_files():
        if path.name not in GUIDE_NAMES or not any(path.is_relative_to(root) for root in GUIDE_ROOTS):
            continue
        paths.append(path)
    return sorted(paths)


def _scan_paths(paths: list[Path]) -> list[str]:
    """Every uncited measured bullet in the given guide files."""
    found = []
    for path in paths:
        try:
            relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        except ValueError:
            relative = path.as_posix()
        for number, line in _uncited_bullets(path.read_text(encoding="utf-8", errors="replace")):
            found.append(f"{relative}:{number}: {line}")
    return found


def _scan() -> list[str]:
    """Every uncited measured bullet across component guides and READMEs."""
    return _scan_paths(_guide_paths())


def main(*, scan: Callable[[], list[str]] | None = None) -> int:
    found = _scan() if scan is None else scan()
    emit_findings(found[:MAX_REPORTED])
    if len(found) > MAX_REPORTED:
        print(f"[WARN] {len(found) - MAX_REPORTED} further uncited bullet(s); output bounded at {MAX_REPORTED}")
    if found:
        print(f"[FAIL] Uncited numbers: {len(found)} measured bullet(s) without a run id")
        return 1
    print("[OK] Uncited numbers: 0 measured bullets without a run id")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
