"""Dead definitions and unreachable blocks, detected by vulture under this repository's policy.

Vulture owns detection. This module owns what counts as a finding, because its raw output on this
tree is 182 lines and almost none of them can be deleted:

- `unused method` and `unused attribute` are read outside the scan. `http.server` calls
  `close_connection` and `daemon_threads`, Win32 reads `LimitFlags`, and the speech servers read
  `length_scale` and `noise_scale` from a JSON body, so none of those names appears in a call this
  scan can see.
- `unused variable` is either an exported catalog constant (`config/models/ids.py`), which its
  importer names, or a local, which ruff already owns as F841.
- An `unused function` or `unused class` has no reader anywhere, and deleting it is the action this
  section exists to prompt. The exception is a class in a `test_*.py` file: `registry.py` discovers it from
  the file, so deleting it would silently remove coverage rather than dead weight. Unreachable blocks keep
  vulture's own full-confidence report.

A commit is a different question from a push: a definition can only become dead when a reference to
it disappears, so a change that names the same identifiers as its upstream copy cannot move vulture's
verdict, and the scan is skipped.

A data file is the same question as a definition: a tracked config under `scripts/config` exists to be
read, so one whose name appears in no tracked reader is weight too. That half warns instead of failing,
because a loader that walks a folder reads real files no caller names, and nothing here deletes a file.
"""

import argparse
import ast
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.reuse import MAX_REPORTED
from scripts.review.section_output import emit_findings
from scripts.shared.file_sets import git_text_or_none, maintained_files, tracked_files
from scripts.shared.import_graph import ast_parse_text_or_file
from scripts.shared.tables import render_table

MIN_CONFIDENCE = "60"
ACTIONABLE = re.compile(r": (?:unused (?:function|class)|unreachable code)\b")
# data files, not prose: a config under the config tree that a reader would have to name
DATA_SUFFIXES = frozenset({".json", ".yaml", ".yml"})
# a file a loader finds by walking its folder, so no caller ever names it
WALKED = frozenset({"workflows"})
# the text that can name a file: code, batch files and docs, never another data file's contents
REFERENCES = frozenset({".py", ".bat", ".md", ".toml"})


def relative_name(line: str) -> str:
    """The repo-relative posix path a vulture finding names."""
    name = line.split(":", 1)[0]
    path = Path(name)
    try:
        return path.resolve().relative_to(project_cfg.BASE_DIR.resolve()).as_posix()
    except (OSError, ValueError):
        return Path(name.replace("\\", "/")).as_posix()


def is_discovered_test(path: str) -> bool:
    """Whether `registry.py` finds this file's classes by scanning it rather than by an import."""
    return path.startswith("scripts/tests/cases/") and Path(path).name.startswith("test_")


def findings(output: str) -> list[str]:
    """Vulture findings whose name has no reader anywhere, or whose block no path reaches."""
    kept = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or not ACTIONABLE.search(line):
            continue
        # a discovered test class is read by the suite, even though no import statement names it
        if "unused class" in line and is_discovered_test(relative_name(line)):
            continue
        kept.append(line)
    return kept


def identifiers(tree: ast.Module) -> Counter[str]:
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


def verdict_cannot_change(paths: list[str], root: Path | None = None) -> bool:
    """Whether every changed file names the same identifiers as its upstream copy.

    A definition becomes dead only when a reference to it disappears, and a new one becomes dead only
    when it arrives without a reference, so an unchanged identifier multiset means vulture has nothing
    new to say. An unreadable file, a missing upstream copy or an empty change set answers False.
    """
    base = project_cfg.BASE_DIR if root is None else root
    if not paths:
        return False
    for path in paths:
        current = base / path
        if not current.is_file():
            return False
        previous = git_text_or_none("show", f"@{{upstream}}:{path}", root=root)
        before = ast_parse_text_or_file(previous) if previous else None
        after = ast_parse_text_or_file(current)
        if before is None or after is None or identifiers(before) != identifiers(after):
            return False
    return True


def data_candidates(paths: list[Path] | None = None) -> list[Path]:
    """Tracked config files a reader would have to name, minus the folders a loader walks."""
    considered = tracked_files() if paths is None else paths
    return [
        path
        for path in considered
        if path.suffix in DATA_SUFFIXES
        and path.is_relative_to(project_cfg.CONFIG_DIR)
        and path.parent.name not in WALKED
    ]


def detect_orphans(candidates: list[Path], corpus: list[Path]) -> list[str]:
    """Which candidate files no corpus file names, as repo-relative paths when they are in the repo."""
    text = {path: path.read_text(encoding="utf-8", errors="ignore") for path in corpus if path.is_file()}
    orphans = []
    for candidate in candidates:
        pattern = re.compile(rf"\b{re.escape(candidate.name)}\b")
        if not any(pattern.search(body) for path, body in text.items() if path != candidate):
            orphans.append(_reported(candidate))
    return sorted(orphans)


def _reported(path: Path) -> str:
    """A path as a reader recognizes it, falling back to the full one outside the checkout."""
    try:
        return path.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return path.as_posix()


def orphan_data(paths: list[Path] | None = None) -> int:
    """Warn about config files nothing names. Always succeeds, because a kept file is the caller's call."""
    candidates = data_candidates(paths)
    if not candidates:
        print("[OK] Orphan data: no config file to judge")
        return 0
    corpus = [path for path in tracked_files() if path not in candidates and path.suffix in REFERENCES]
    orphans = detect_orphans(candidates, corpus)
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


def scoped(python_files: list[str], root: Path | None = None, data_changed: bool = False) -> int:
    """Scan the tree unless the change cannot move the verdict, which keeps a commit cheap.

    The orphan half reads the tracked file list, which starts a git process, so it runs only when a
    data file changed rather than on every commit that happens to touch code.
    """
    if verdict_cannot_change(python_files, root):
        print(f"[OK] Dead code: no identifier changed in {len(python_files)} file(s), the verdict cannot move")
        return orphan_data() if data_changed else 0
    return main([])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="files to scan (default: every maintained Python file)")
    # the orphan half needs the tracked list, which starts a git process. It is opt-in for that reason
    parser.add_argument("--orphans", action="store_true", help="also report data files no reader names")
    args = parser.parse_args(argv)
    if args.paths:
        # an explicit list still chunks, because the Windows command-line limit caps one invocation
        paths = [Path(item) for item in args.paths]
        invocations = [[str(path) for path in paths[start : start + 200]] for start in range(0, len(paths), 200)]
    else:
        # the whole tree goes as one directory argument: per-file chunks hide cross-file readers from
        # vulture, and one argument per file crosses the Windows command-line limit
        paths = [path for path in maintained_files() if path.suffix == ".py"]
        invocations = [[str(project_cfg.SCRIPTS_DIR)]]
    output = []
    for invocation in invocations:
        result = subprocess.run(
            [sys.executable, "-m", "vulture", *invocation, "--min-confidence", MIN_CONFIDENCE],
            cwd=project_cfg.BASE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        # vulture: 0 nothing found, 3 dead code found, 1 invalid input, 2 bad arguments
        if result.returncode not in (0, 3):
            print(f"[FAIL] vulture could not scan: {(result.stderr or '').strip()[:400] or result.returncode}")
            return 1
        output.append(result.stdout or "")
    found = findings("\n".join(output))
    emit_findings(found[:MAX_REPORTED])
    if not found:
        print(f"[OK] Dead code: {len(paths)} files, nothing unreferenced")
    else:
        print(f"[FAIL] Dead code: {len(found)} finding(s); a definition with no reader is safe to delete")
    if args.orphans:
        orphan_data()
    # the orphan half warns only. A data file with no reader never fails the section
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
