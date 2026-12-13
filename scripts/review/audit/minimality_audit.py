"""Report runners that create more than their claim needs.

Minimality by kind: a probe asserts a live capability, so one warmup plus one or two measured
creations support it. A benchmark claims medians, so repetitions up to five are the measurement,
not waste. Both kinds should be able to run a subset (one arm, one case) instead of the whole
matrix when only part of the answer is in question. This report flags repeat defaults above the
kind's limit and multi-case screens with no subset selector. It only reports.
"""

import argparse
import ast
import re
from pathlib import Path

from scripts.config import project_config as project_cfg

REPEAT_LIMITS = {"probes": 2, "benchmarks": 5}
MAX_GROUP_CASES = 4


def kind_of(relative: Path) -> str | None:
    """The kind a runner path claims, or None outside the audited trees."""
    parts = relative.parts
    if parts[:1] == ("benchmarks",):
        return "benchmarks"
    if parts[:3] == ("tests", "cases", "probes"):
        return "probes"
    return None


def repeat_defaults(text: str) -> list[int]:
    """Every `--repeat(s)` argparse default in one file."""
    found = []
    for match in re.finditer(r"--repeats?\b", text):
        window = text[match.start() : match.start() + 200]
        default = re.search(r"default=(\d+)", window)
        if default:
            found.append(int(default.group(1)))
    return found


def group_sizes(text: str) -> dict[str, int]:
    """Case counts per literal group in a `setting_cases`-style dispatch, by group name."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    sizes: dict[str, int] = {}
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
                    sizes[str(comparator.value)] = len(statement.value.elts)
    return sizes


def findings_for(relative: Path, text: str) -> list[str]:
    """Minimality findings for one runner file."""
    kind = kind_of(relative)
    if kind is None:
        return []
    shown = relative.as_posix()
    found = []
    limit = REPEAT_LIMITS[kind]
    for repeats in repeat_defaults(text):
        if repeats > limit:
            found.append(f"{shown}: repeat default {repeats} exceeds the {kind} limit of {limit}")
    if "--only" not in text and "--arm" not in text and "--tasks" not in text and "--case" not in text:
        for group, size in sorted(group_sizes(text).items()):
            if size > MAX_GROUP_CASES:
                found.append(f"{shown}: group {group} runs {size} cases with no subset selector")
    return found


def scan() -> list[str]:
    """Every minimality finding across the benchmark and probe trees."""
    found: list[str] = []
    for root in (project_cfg.SCRIPTS_DIR / "benchmarks", project_cfg.TEST_CASES_DIR / "probes"):
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts or path.name == "__init__.py":
                continue
            relative = path.relative_to(project_cfg.SCRIPTS_DIR)
            found.extend(findings_for(relative, path.read_text(encoding="utf-8", errors="replace")))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    for line in scan():
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
