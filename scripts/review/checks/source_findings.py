"""Shared scan and report path for checks that diagnose maintained Python outside the tests tree."""

from collections.abc import Callable
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.core.config import REVIEW
from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.core.sources import check_parser, check_targets
from scripts.shared.file_sets import maintained_files
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import save_findings
from scripts.shared.tables import render_table

Finding = tuple[str, int, str]


def scan(
    detector: Callable[[Path], list[Finding]], paths: list[Path] | None = None, *, root: Path | None = None
) -> list[Finding]:
    """Run one file detector over maintained Python outside the tests tree."""
    base = project_cfg.BASE_DIR if root is None else root
    found: list[Finding] = []
    for path in maintained_files() if paths is None else paths:
        if path.suffix != ".py":
            continue
        try:
            relative = path.relative_to(base).as_posix()
        except ValueError:
            relative = display_path(path)
        if relative.startswith(REVIEW.test_prefix):
            continue
        found.extend(detector(path))
    return found


def report(
    argv: list[str] | None,
    description: str | None,
    column: str,
    verdict: str,
    unit: str,
    finder: Callable[[list[Path] | None], list[Finding]],
) -> int:
    """Parse paths, run one finder and print its bounded table and verdict."""
    args = check_parser(description or "").parse_args(argv)
    over = finder(check_targets(args.paths, (".py",)))
    if over:
        table = [[relative, str(line), detail] for relative, line, detail in over[:MAX_REPORTED]]
        print(render_table(table, ("file", "line", column)))
    if len(over) > MAX_REPORTED:
        saved = save_findings([f"{relative}:{line}: {detail}" for relative, line, detail in over])
        print(
            f"[WARN] {len(over) - MAX_REPORTED} further findings not shown; full list of {len(over)}: "
            f"{display_path(saved)}"
        )
    print(f"[{'FAIL' if over else 'OK'}] {verdict}: {len(over)} {unit}")
    return 1 if over else 0
