"""Report measured numbers in component guides that cite no evidence run.

Facts in this repository are generated or cited. Prose carries decisions. A guide bullet that
states a measured value (throughput, sizes, percentages, seconds) without naming the run folder
that produced it is a fact only prose vouches for, and it drifts silently when the run is pruned
or the number was misremembered. This report lists those bullets so each gets its run id cited,
or the number removed. It only reports.

a measurement is a decimal with any unit, or an integer carrying an explicit unit word.
  settings (a clip length, a context size) carry neither and stay decision prose
"""

import re
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.cli import report_scan
from scripts.shared.file_sets import maintained_files

MEASURED = re.compile(r"\d+\.\d+\s*(?:tok/s|MiB|GB|%|s\b|seconds?\b)|\d+\s*(?:tok/s|MiB|GB|%|seconds?\b)")
RUN_ID = re.compile(r"\b1\d{16,19}\b")
GUIDE_ROOTS = (project_cfg.CONFIG_DIR, project_cfg.SCRIPTS_DIR / "launchers")
GUIDE_NAMES = frozenset({"TUNING.md", "README.md"})


def _bullets(text: str) -> list[str]:
    """Bullet units: a `- ` line plus its continuation lines, stopping at tables and headings.

    Tables are out of scope: their rows carry their own links column by column, and sweeping them
    in would flag every summary row that points at a guide instead of a run.
    """
    bullets: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("- "):
            if current:
                bullets.append("\n".join(current))
            current = [line]
        elif current and line.strip() and not line.startswith(("|", "#")):
            current.append(line)
        elif current:
            bullets.append("\n".join(current))
            current = []
    if current:
        bullets.append("\n".join(current))
    return bullets


def _uncited_bullets(text: str) -> list[str]:
    """Bullets stating a measured value with no run id on the same bullet."""
    found = []
    for bullet in _bullets(text):
        if MEASURED.search(bullet) and not RUN_ID.search(bullet):
            found.append(bullet.strip().splitlines()[0][:120] if bullet.strip() else "")
    return [line for line in found if line]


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
        for line in _uncited_bullets(path.read_text(encoding="utf-8", errors="replace")):
            found.append(f"{relative}: {line}")
    return found


def _scan() -> list[str]:
    """Every uncited measured bullet across component guides and READMEs."""
    return _scan_paths(_guide_paths())


def main() -> int:
    return report_scan(__doc__, _scan)


if __name__ == "__main__":
    raise SystemExit(main())
