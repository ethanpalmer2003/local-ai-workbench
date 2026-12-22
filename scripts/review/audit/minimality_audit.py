"""Report runners that create more than their claim needs.

Minimality by kind: a probe asserts a live capability, so one warmup plus one or two measured
creations support it. A benchmark claims medians, so repetitions up to five are the measurement,
not waste. Both kinds should be able to run a subset (one arm, one case) instead of the whole
matrix when only part of the answer is in question. This report flags repeat defaults above the
kind's limit and multi-case screens with no subset selector. It only reports.
"""

import ast
import re
from pathlib import Path

from scripts.review.core.config import REVIEW
from scripts.shared.cli import report_scan

REPEAT_LIMITS = {"probes": 2, "benchmarks": 5}
MAX_GROUP_CASES = 4


def _kind_of(relative: Path) -> str | None:
    """The kind a runner path claims, or None outside the audited trees."""
    kind = REVIEW.kind_of(relative)
    return kind if kind in REPEAT_LIMITS else None


def _repeat_defaults(text: str) -> list[tuple[int, int]]:
    """Every `--repeat(s)` argparse default in one file, as (value, line of the default)."""
    found = []
    for match in re.finditer(r"--repeats?\b", text):
        window = text[match.start() : match.start() + 200]
        default = re.search(r"default=(\d+)", window)
        if default:
            line = text.count("\n", 0, match.start() + default.start()) + 1
            found.append((int(default.group(1)), line))
    return found


def _group_sizes(text: str) -> dict[str, tuple[int, int]]:
    """Case counts and return line per literal group in a `setting_cases` dispatch, by group name."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    sizes: dict[str, tuple[int, int]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name != "setting_cases":
            continue
        for item in ast.walk(node):
            if not isinstance(item, ast.If) or not isinstance(item.test, ast.Compare):
                continue
            left = item.test.left
            if not (isinstance(left, ast.Name) and left.id == "group" and item.test.comparators):
                continue
            comparator = item.test.comparators[0]
            if not isinstance(comparator, ast.Constant):
                continue
            for statement in item.body:
                if isinstance(statement, ast.Return) and isinstance(statement.value, ast.List):
                    sizes[str(comparator.value)] = (len(statement.value.elts), statement.lineno)
    return sizes


def _findings_for(relative: Path, text: str) -> list[str]:
    """Minimality findings for one runner file."""
    kind = _kind_of(relative)
    if kind is None:
        return []
    shown = relative.as_posix()
    found = []
    limit = REPEAT_LIMITS[kind]
    for repeats, line in _repeat_defaults(text):
        if repeats > limit:
            found.append(f"{shown}:{line}: repeat default {repeats} exceeds the {kind} limit of {limit}")
    if "--only" not in text and "--arm" not in text and "--tasks" not in text and "--case" not in text:
        for group, (size, line) in sorted(_group_sizes(text).items()):
            if size > MAX_GROUP_CASES:
                found.append(f"{shown}:{line}: group {group} runs {size} cases with no subset selector")
    return found


def _scan() -> list[str]:
    """Every minimality finding across the benchmark and probe trees."""
    found: list[str] = []
    for relative, text in REVIEW.python_sources((REVIEW.benchmark_root, REVIEW.probe_root)):
        found.extend(_findings_for(relative, text))
    return found


def main() -> int:
    return report_scan(__doc__, _scan)


if __name__ == "__main__":
    raise SystemExit(main())
