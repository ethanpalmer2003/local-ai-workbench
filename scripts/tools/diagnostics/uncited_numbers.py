"""Report measured numbers in tuning guides that cite no evidence run.

Facts in this repository are generated or cited. Prose carries decisions. A tuning bullet that
states a measured value (throughput, sizes, percentages, seconds) without naming the run folder
that produced it is a fact only prose vouches for, and it drifts silently when the run is pruned
or the number was misremembered. This report lists those bullets so each gets its run id cited,
or the number removed. It only reports.
"""

import argparse
import re

from scripts.config import project_config as project_cfg

# a measurement is a decimal with any unit, or an integer carrying an explicit unit word.
#   settings (a clip length, a context size) carry neither and stay decision prose
MEASURED = re.compile(r"\d+\.\d+\s*(?:tok/s|MiB|GB|%|s\b|seconds?\b)|\d+\s*(?:tok/s|MiB|GB|%|seconds?\b)")
RUN_ID = re.compile(r"\b1\d{16,19}\b")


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


def uncited_bullets(text: str) -> list[str]:
    """Bullets stating a measured value with no run id on the same bullet."""
    found = []
    for bullet in _bullets(text):
        if MEASURED.search(bullet) and not RUN_ID.search(bullet):
            found.append(bullet.strip().splitlines()[0][:120] if bullet.strip() else "")
    return [line for line in found if line]


def scan() -> list[str]:
    """Every uncited measured bullet across the component tuning guides."""
    found = []
    for path in sorted(project_cfg.SCRIPTS_DIR.glob("config/*/TUNING.md")):
        for line in uncited_bullets(path.read_text(encoding="utf-8", errors="replace")):
            found.append(f"{path.parent.name}: {line}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    for line in scan():
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
