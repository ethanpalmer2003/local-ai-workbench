"""Print the agent restrictions, read from their owners instead of restated here.

`python -m scripts.review.registries.restrictions` numbers every row of the enforced-limit table in
[.agents/rules/RESTRICTIONS.md]. `--all` adds the process-failure rows from [.agents/skills/custom/failure-modes/SKILL.md] and the
harness rules from [.agents/rules/HARNESS.md], [.agents/rules/windows/DEEPSEEK-HARNESS.md] and [.agents/rules/windows/CODEX-HARNESS.md].
The prose stays in those files. This command only renders it, so it reads and never judges, and always
exits 0.
"""

import argparse
import posixpath
import re
import sys
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.tables import render_table

RESTRICTIONS = Path(".agents/rules/RESTRICTIONS.md")
FAILURES = Path(".agents/skills/custom/failure-modes/SKILL.md")
HARNESS_PAGES = (
    Path(".agents/rules/HARNESS.md"),
    Path(".agents/rules/windows/DEEPSEEK-HARNESS.md"),
    Path(".agents/rules/windows/CODEX-HARNESS.md"),
)
LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
DASHES = re.compile(r":?-+:?")


def _cells(line: str) -> list[str]:
    """One Markdown table row's columns, without the outer pipes."""
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_separator(row: list[str]) -> bool:
    """The `| --- |` row that marks a header, which is formatting rather than a rule."""
    return bool(row) and all(DASHES.fullmatch(cell) for cell in row)


def _tables(path: Path) -> list[list[list[str]]]:
    """Every table in a document, each as its header followed by its rows."""
    blocks: list[list[list[str]]] = []
    current: list[list[str]] = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("|"):
            row = _cells(line)
            if not _is_separator(row):
                current.append(row)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def _resolve(text: str, folder: Path) -> str:
    """A relative Markdown link becomes the path it points at, so the terminal says where to read."""

    def replace(match: re.Match[str]) -> str:
        label, target = match.group(1), match.group(2)
        if "://" in target:
            return f"{label} {target}"
        return f"{label} ({posixpath.normpath(f'{folder.as_posix()}/{target}')})"

    return LINK.sub(replace, text)


def _heading(path: Path) -> str:
    """The table heading a reader expects, using a skill's directory name for `SKILL.md`."""
    name = path.parent.name if path.name == "SKILL.md" else path.stem
    return name.replace("-", " ").title()


def _print_tables(path: Path, start: int = 1) -> int:
    """Number every row from `start`, labeling the remaining columns by their header. Returns the count."""
    print(f"\n[INFO] ### {_heading(path)} ({path.as_posix()})")
    printed = start - 1
    for table in _tables(project_cfg.BASE_DIR / path):
        labels = [header.lower() for header in table[0][1:]]
        for row in table[1:]:
            printed += 1
            print(f"[INFO] {printed:2}. {_resolve(row[0], path.parent)}")
            for label, value in zip(labels, row[1:], strict=False):
                print(f"    {label}: {_resolve(value, path.parent)}")
    return printed - start + 1


def _print_harness(start: int = 1) -> int:
    """The harness pages' rule bullets as they are written, since their prose is already the owner."""
    printed = start - 1
    lines: list[str] = []
    for page in HARNESS_PAGES:
        lines.append(f"### {page.stem.replace('-', ' ').title()} ({page.as_posix()})")
        rules = [
            line.removeprefix("- ")
            for line in (project_cfg.BASE_DIR / page).read_text(encoding="utf-8-sig").splitlines()
            if line.startswith("- ")
        ]
        for rule in rules:
            printed += 1
            lines.append(f"{printed:2}. {rule}")
    if lines:
        print(render_table([[line] for line in lines], ("harness rules",)))
    return printed - start + 1


def main(argv: list[str] | None = None) -> int:
    """Render the restriction table, and with `--all` the failure and harness rules too.

    a redirected console is not UTF-8 by default, and
    the owner prose carries an arrow
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="add the process-failure rows and the harness rules")
    args = parser.parse_args(argv)
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding="utf-8", errors="replace")
    printed = _print_tables(RESTRICTIONS)
    if args.all:
        printed += _print_tables(FAILURES, start=printed + 1)
        printed += _print_harness(start=printed + 1)
    print(f"\n[OK] {printed} restrictions printed; owners: {RESTRICTIONS.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
