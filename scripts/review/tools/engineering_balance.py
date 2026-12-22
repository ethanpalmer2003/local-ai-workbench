"""Report over- and under-engineering candidates with possible pros and cons for a human call.

The audit measures structural signals: a wide CLI or public surface can mean over-engineering, while
long functions and broad exception handlers can mean under-engineering. A signal is not a verdict.
Each row gives a possible pro and a possible con, and the reader makes the call. It only reports.
"""

import argparse
import ast
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from scripts.config import project_config as project_cfg
from scripts.review.audit.inventory_code import maintained_python
from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.tools import handoff
from scripts.shared.file_sets import GitError, NoUpstreamError, changed_since_upstream
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import save_findings
from scripts.shared.tables import render_table

MANY_OPTIONS = 10


class Candidate(NamedTuple):
    """One structural signal, its possible reading and both sides of the trade-off."""

    relative: str
    signal: str
    reading: str
    pro: str
    con: str


def _option_flags(tree: ast.AST) -> set[str]:
    """Distinct long CLI flags declared by `add_argument` calls in one module."""
    flags: set[str] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != "add_argument":
            continue
        for argument in node.args:
            if (
                isinstance(argument, ast.Constant)
                and isinstance(argument.value, str)
                and argument.value.startswith("--")
            ):
                flags.add(argument.value)
    return flags


def _public_functions(tree: ast.Module) -> int:
    """Top-level public functions, the same surface handoff ranks."""
    return sum(
        1
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and not node.name.startswith("_")
    )


def _broad_handlers(tree: ast.AST) -> int:
    """Exception handlers catching bare Exception or BaseException."""
    return sum(1 for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler) and handoff.broad_except(node))


def _candidates_for(relative: str, text: str) -> list[Candidate]:
    """Every over- and under-engineering candidate above a threshold in one source file."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    found: list[Candidate] = []
    flags = _option_flags(tree)
    if len(flags) >= MANY_OPTIONS:
        found.append(
            Candidate(
                relative,
                f"many CLI options ({len(flags)})",
                "over candidate",
                "each distinct run variation is explicit",
                "more switches and combinations to document and test",
            )
        )
    public = _public_functions(tree)
    if public > handoff.WIDE_SURFACE:
        found.append(
            Candidate(
                relative,
                f"wide public surface ({public} functions)",
                "over candidate",
                "each task has a named entry point",
                "callers must choose among many entry points",
            )
        )
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        span = (node.end_lineno or node.lineno) - node.lineno + 1
        if span > handoff.LONG_FUNCTION:
            found.append(
                Candidate(
                    relative,
                    f"long function {node.name} (line {node.lineno})",
                    f"under candidate ({span} lines)",
                    "the whole flow stays in one place",
                    "branches and failure paths are harder to test and review",
                )
            )
    handlers = _broad_handlers(tree)
    if handlers:
        found.append(
            Candidate(
                relative,
                f"broad exception handlers ({handlers})",
                "under candidate",
                "a failure stays contained at the boundary",
                "an expected failure can be hidden or misclassified",
            )
        )
    return found


def _scan(paths: Iterable[Path]) -> list[Candidate]:
    """Candidates across the given Python files."""
    found: list[Candidate] = []
    for path in paths:
        if path.suffix != ".py":
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        relative = display_path(path)
        found.extend(_candidates_for(relative, text))
    return found


def _target_files(values: list[str]) -> list[Path]:
    """Python files named directly or collected under the given folders, in path order."""
    if not values:
        return list(maintained_python(project_cfg.SCRIPTS_DIR))
    files: list[Path] = []
    for value in values:
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = project_cfg.BASE_DIR / candidate
        if candidate.is_dir():
            files.extend(maintained_python(candidate))
        elif candidate.is_file():
            files.append(candidate)
        else:
            raise FileNotFoundError(value)
    return sorted(dict.fromkeys(files))


def _changed_python_files() -> list[Path]:
    """Working-tree and unpushed Python files, or every production file when git has no upstream."""
    try:
        changed = changed_since_upstream()
    except (GitError, NoUpstreamError):
        return _target_files([])
    return [
        project_cfg.BASE_DIR / path
        for path in changed
        if path.endswith(".py") and (project_cfg.BASE_DIR / path).is_file()
    ]


def main(argv: list[str] | None = None) -> int:
    """Print one row per engineering-balance candidate. Never edit or fail on a candidate."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="files or folders to audit (default: changed Python files)")
    parser.add_argument(
        "--all", action="store_true", help="audit every production Python file instead of the change set"
    )
    args = parser.parse_args(argv)
    try:
        files = _target_files(args.paths) if args.paths else _target_files([]) if args.all else _changed_python_files()
        candidates = _scan(files)
    except FileNotFoundError as error:
        print(f"[FAIL] Engineering balance: no such path: {error}")
        return 1
    if not candidates:
        print("[OK] Engineering balance: no changed candidate above the thresholds; pass paths or --all to widen")
        return 0
    rows = [[item.relative, item.signal, item.reading, item.pro, item.con] for item in candidates[:MAX_REPORTED]]
    print(render_table(rows, ("file", "signal", "reading", "pro", "con")))
    if len(candidates) > MAX_REPORTED:
        saved = save_findings(
            [f"{item.relative}: {item.signal} | {item.reading} | {item.pro} | {item.con}" for item in candidates]
        )
        print(
            f"[WARN] {len(candidates) - MAX_REPORTED} further candidate(s) not shown; "
            f"full list of {len(candidates)}: {display_path(saved)}"
        )
    print(f"[INFO] Engineering balance: {len(candidates)} candidate(s); the reader makes the call")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
