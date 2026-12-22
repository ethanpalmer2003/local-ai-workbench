"""Dead definitions and unreachable blocks, detected by vulture under this repository's policy."""

import argparse
import ast
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.file_sets import git_text_or_none, maintained_files, tracked_files
from scripts.shared.import_graph import ast_parse_text_or_file
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_capped
from scripts.shared.tables import render_table

MIN_CONFIDENCE = "60"
ACTIONABLE = re.compile(r": (?:unused (?:function|class)|unreachable code)\b")
DATA_SUFFIXES = frozenset({".json", ".yaml", ".yml"})
WALKED = frozenset({"workflows"})
REFERENCES = frozenset({".py", ".bat", ".md", ".toml"})


def _relative_name(line: str) -> str:
    """The repo-relative posix path a vulture finding names."""
    name = line.split(":", 1)[0]
    path = Path(name)
    try:
        return path.resolve().relative_to(project_cfg.BASE_DIR.resolve()).as_posix()
    except (OSError, ValueError):
        return Path(name.replace("\\", "/")).as_posix()


def _suite_modules() -> frozenset[str]:
    """The modules `registry.py` lists its suite classes from, read as data, not imported."""
    tree = ast_parse_text_or_file(project_cfg.TESTS_DIR / "registry.py")
    if tree is None:
        return frozenset()
    modules = set()
    for node in tree.body:
        target = node.target if isinstance(node, ast.AnnAssign) else None
        targets = node.targets if isinstance(node, ast.Assign) else []
        named = (target is not None and isinstance(target, ast.Name) and target.id == "SUITE_REFERENCES") or any(
            isinstance(item, ast.Name) and item.id == "SUITE_REFERENCES" for item in targets
        )
        value = node.value if isinstance(node, (ast.AnnAssign, ast.Assign)) else None
        if not named or not isinstance(value, ast.Tuple):
            continue
        for entry in value.elts:
            if isinstance(entry, ast.Tuple) and entry.elts and isinstance(entry.elts[0], ast.Constant):
                modules.add(str(entry.elts[0].value))
    return frozenset(modules)


def _is_discovered_test(path: str) -> bool:
    """Whether `registry.py` reads this file's classes by discovery or by its suite list."""
    if path.startswith("scripts/tests/cases/") and Path(path).name.startswith("test_"):
        return True
    return ".".join(Path(path).with_suffix("").parts) in _suite_modules()


def _findings(output: str) -> list[str]:
    """Vulture findings whose name has no reader anywhere, or whose block no path reaches.

    a discovered test class is read by the suite, even
    though no import statement names it
    """
    kept = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or not ACTIONABLE.search(line):
            continue
        if "unused class" in line and _is_discovered_test(_relative_name(line)):
            continue
        kept.append(line)
    return kept


def _identifiers(tree: ast.Module) -> Counter[str]:
    """Every identifier a file defines, imports or names, which is all vulture can react to."""
    names: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names[node.id] += 1
        elif isinstance(node, ast.Attribute):
            names[node.attr] += 1
        elif isinstance(node, ast.Import | ast.ImportFrom):
            names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names[node.name] += 1
        elif isinstance(node, ast.arg):
            names[node.arg] += 1
    return names


def _verdict_cannot_change(
    paths: list[str], root: Path | None = None, *, git_text: Callable[..., str | None] | None = None
) -> bool:
    """Whether every changed file names the same _identifiers as its upstream copy.

    A definition becomes dead only when a reference to it disappears. A new one becomes dead only
    when it arrives without a reference, so an unchanged identifier multiset means vulture has
    nothing new to say. An unreadable file, a missing upstream copy or an empty change set answers
    False.
    """
    base = project_cfg.BASE_DIR if root is None else root
    if not paths:
        return False
    read = git_text_or_none if git_text is None else git_text
    for path in paths:
        current = base / path
        if not current.is_file():
            return False
        previous = read("show", f"@{{upstream}}:{path}", root=root)
        before = ast_parse_text_or_file(previous) if previous else None
        after = ast_parse_text_or_file(current)
        if before is None or after is None or _identifiers(before) != _identifiers(after):
            return False
    return True


def _data_candidates(paths: list[Path] | None = None) -> list[Path]:
    """Tracked config files a reader would have to name, minus the folders a loader walks."""
    considered = tracked_files() if paths is None else paths
    return [
        path
        for path in considered
        if path.suffix in DATA_SUFFIXES
        and path.is_relative_to(project_cfg.CONFIG_DIR)
        and path.parent.name not in WALKED
    ]


def _detect_orphans(candidates: list[Path], corpus: list[Path]) -> list[str]:
    """Which candidate files no corpus file names, as repo-relative paths when they are in the repo."""
    text = {path: path.read_text(encoding="utf-8", errors="ignore") for path in corpus if path.is_file()}
    orphans = []
    for candidate in candidates:
        pattern = re.compile(rf"\b{re.escape(candidate.name)}\b")
        if not any(pattern.search(body) for path, body in text.items() if path != candidate):
            orphans.append(display_path(candidate))
    return sorted(orphans)


def _orphan_data(
    paths: list[Path] | None = None,
    *,
    candidates_fn: Callable[[list[Path] | None], list[Path]] | None = None,
    tracked_fn: Callable[[], list[Path]] | None = None,
) -> int:
    """Warn about config files nothing names. Always succeeds, because a kept file is the caller's call."""
    provider = _data_candidates if candidates_fn is None else candidates_fn
    candidates = provider(paths)
    if not candidates:
        print("[OK] Orphan data: no config file to judge")
        return 0
    tracked = tracked_files if tracked_fn is None else tracked_fn
    corpus = [path for path in tracked() if path not in candidates and path.suffix in REFERENCES]
    orphans = _detect_orphans(candidates, corpus)
    if orphans:
        print(
            render_table(
                [[str(orphan), "has no reader; delete it or name it where it is used"] for orphan in orphans],
                ("file", "finding"),
            )
        )
    if not orphans:
        print(f"[OK] Orphan data: {len(candidates)} config file(s), each named by a reader")
    return 0


def scoped(
    python_files: list[str],
    root: Path | None = None,
    data_changed: bool = False,
    *,
    verdict: Callable[..., bool] | None = None,
    scan: Callable[[list[str]], int] | None = None,
    orphan: Callable[[], int] | None = None,
) -> int:
    """Scan the tree unless the change cannot move the verdict, which keeps a commit cheap.

    The orphan half reads the tracked file list, which starts a git process, so it runs only when a
    data file changed rather than on every commit that happens to touch code.
    """
    can_skip = _verdict_cannot_change if verdict is None else verdict
    if can_skip(python_files, root):
        print(f"[OK] Dead code: {len(python_files)} file(s) unchanged, verdict stands")
        if data_changed:
            return (_orphan_data if orphan is None else orphan)()
        return 0
    run_scan = main if scan is None else scan
    return run_scan([])


def main(argv: list[str] | None = None, *, executor: Callable[..., Any] | None = None) -> int:
    """Report dead code from vulture, bounded to the change at commit.

    The orphan half needs the tracked list, which starts a git process, so it is opt-in. An explicit
    list still chunks because the Windows command-line limit caps one invocation. The whole tree
    goes as one directory argument. Per-file chunks would hide cross-file readers from vulture. Exit
    codes are 0 for clean, 3 for dead code, 1 for invalid input and 2 for bad arguments. The orphan
    half only warns, and a data file with no reader never fails the section.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="files to scan (default: every maintained Python file)")
    parser.add_argument("--orphans", action="store_true", help="also report data files no reader names")
    args = parser.parse_args(argv)
    if args.paths:
        paths = [Path(item) for item in args.paths]
        invocations = [[str(path) for path in paths[start : start + 200]] for start in range(0, len(paths), 200)]
    else:
        paths = [path for path in maintained_files() if path.suffix == ".py"]
        invocations = [[str(project_cfg.SCRIPTS_DIR)]]
    execute = subprocess.run if executor is None else executor
    output = []
    for invocation in invocations:
        result = execute(
            [sys.executable, "-m", "vulture", *invocation, "--min-confidence", MIN_CONFIDENCE],
            cwd=project_cfg.BASE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode not in (0, 3):
            shown = ", ".join(display_path(Path(item)) for item in invocation[:3])
            extra = f" (+{len(invocation) - 3} more)" if len(invocation) > 3 else ""
            print(
                f"[FAIL] vulture could not scan {shown}{extra}: {(result.stderr or '').strip()[:400] or result.returncode}"
            )
            return 1
        output.append(result.stdout or "")
    found = _findings("\n".join(output))
    emit_capped(found, MAX_REPORTED)
    if not found:
        print(f"[OK] Dead code: {len(paths)} files, nothing unreferenced")
    else:
        print(f"[FAIL] Dead code: {len(found)} finding(s); a definition with no reader is safe to delete")
    if args.orphans:
        _orphan_data()
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
