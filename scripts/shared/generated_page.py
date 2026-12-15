"""The one write-or-check step every generated page uses.

Each generator renders a page and this decides what to do with it: with `--check`, compare and report a
stale page. Otherwise write it. The command that regenerates is named in the message, so a reader who
sees a stale report knows where to run it.
"""

import argparse
from pathlib import Path

from scripts.config import project_config as project_cfg


def page_arguments(description: str | None, argv: list[str] | None = None) -> argparse.Namespace:
    """Parse a generated-page CLI with the shared `--check` flag."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--check", action="store_true", help="Report a stale page and exit non-zero")
    return parser.parse_args(argv)


def publish(page: Path, text: str, check: bool, command: str) -> int:
    """Write the page, or with `check` report whether the committed copy still matches.

    Returns 0 when the page is current or written, 1 when a check found it stale.
    """
    if check:
        current = page.read_text(encoding="utf-8") if page.is_file() else ""
        if current != text:
            print(f"[FAIL] {page.name} is stale; run {command}")
            return 1
        print(f"[OK] {page.name} matches its source")
        return 0
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(text, encoding="utf-8")
    print(f"[OK] {page.relative_to(project_cfg.BASE_DIR)}")
    return 0
