"""Review Windows and Linux mention balance across maintained Markdown documents."""

import re
from pathlib import Path

from src.config import project_config as project_cfg
from src.review.checks.docs_policy import cached_text
from src.shared.tables import render_table

WINDOWS_MENTION = re.compile(r"\bWindows\b")
LINUX_MENTION = re.compile(r"\bLinux\b")


def platform_mention_counts(text: str) -> tuple[int, int]:
    """Windows and Linux mention counts for one document."""
    return len(WINDOWS_MENTION.findall(text)), len(LINUX_MENTION.findall(text))


def _platform_mention_rows(files: list[Path]) -> list[tuple[str, int, int]]:
    """Documents that mention Windows more often than Linux, for review only."""
    rows = []
    for path in files:
        if path.suffix != ".md":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        windows, linux = platform_mention_counts(cached_text(path))
        if windows > linux:
            rows.append((relative, windows, linux))
    return sorted(rows, key=lambda row: (-(row[1] - row[2]), row[0]))


def print_platform_counts(files: list[Path]) -> int:
    """Report Windows-heavy documents without blocking the gate."""
    rows = _platform_mention_rows(files)
    print(f"[INFO] {len(rows)} document(s) mention Windows more often than Linux; review only")
    if rows:
        print(render_table([[row[0], str(row[1]), str(row[2])] for row in rows], ("document", "Windows", "Linux")))
    return 0
