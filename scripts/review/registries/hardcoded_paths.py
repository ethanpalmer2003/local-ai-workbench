"""Paths that a config module owns must not be spelled by hand somewhere else.

`project_config` owns where runtime data lives, and every reader imports it. A literal copy of a
config-owned path is how the same move had to be repeated across five files: the write stayed correct
until the owner changed, then silently kept writing the old place. The check reads joined path literals
(`root / "scripts" / "state"`) as well as plain and Windows-spelled strings, so both separators fail.
It also refuses segmented joins off a config root (`SCRIPTS_DIR / "review" / "lists" / "x.json"`) past
a reviewed per-file baseline, so a folder rename touches the config module instead of every consumer.
Test cases are scanned like any other file, except the named scenario subjects whose literals are inputs.
"""

import argparse
import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import maintained_files, tracked_files

# config-owned trees: a literal naming one of these, at any depth, belongs in project_config
OWNED_ROOTS = ("state", "runs", "data", "frameworks", "trash", "graphify-out")
# a literal that BEGINS with a config-owned tree and a path segment: a component name that merely
#   contains one (`download/frameworks/...`) is not a repo path. Both separators count, because a
#   Windows-spelled copy is the same hand-spelled path
OWNED_NAMES = "|".join(OWNED_ROOTS)
OWNED_PATH = re.compile(rf"^(?:\./)?[\\/]?(?:{OWNED_NAMES})[\\/][^\s\"'`)]")
# in a comment or a data file the path sits mid-line, so any token boundary counts, but a longer
#   component name that merely contains one (`download/frameworks/...`) still does not
TEXT_OWNED = re.compile(rf"(?<![\w/.-])[\\/]?(?:{OWNED_NAMES})[\\/][^\s\"'`)]")
# a checkout's absolute root, or a home directory, spelled inside code: the scripts read these from
#   project_config, and the JavaScript adapters derive them from their own file location
CODE_SUFFIXES = frozenset({".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"})
# a code literal that IS a machine path: a drive root, a home directory, or the checkout's own root
MACHINE_PATH = re.compile(
    rf"(?:[\"'`])(?:[A-Za-z]:[\\/]|/Users/|/home/)|[\"'`]{re.escape(project_cfg.BASE_DIR.as_posix())}(?:[\"'`]|/)"
)
# a file that may name the paths: the owner itself, and this check's own fixtures
OWNERS = frozenset(
    {
        "scripts/config/project_config.py",
        "scripts/review/registries/hardcoded_paths.py",
        "scripts/tests/cases/review/test_hardcoded_paths.py",
    }
)
# a data file whose rows ARE paths, and a test that asserts a resolved path: both spell one on purpose.
# The jscpd report names the trees it ignores, which is its subject.
ALLOWED = frozenset({"scripts/config/models/model_languages.json", "scripts/review/registries/jscpd_report.py"})
# scenario subjects: these tests build fake trees under temp roots or feed a scanner the very strings
# it scans. Their literals are inputs, not copies of an owner path, so each file is named on purpose
# instead of every test case being exempt at once.
TEST_SUBJECTS = frozenset(
    {
        "scripts/tests/cases/coding_agent/pi/background_smoke.mjs",
        "scripts/tests/cases/coding_agent/pi/lens_smoke.mjs",
        "scripts/tests/cases/coding_agent/pi/test_pi_packages.py",
        "scripts/tests/cases/review/test_dead_code.py",
        "scripts/tests/cases/review/checks/test_bare_any.py",
        "scripts/tests/cases/review/checks/test_docs.py",
        "scripts/tests/cases/review/checks/test_handoff.py",
        "scripts/tests/cases/review/checks/test_overlay_access.py",
        "scripts/tests/cases/review/checks/guards/test_folder_rule.py",
        "scripts/tests/cases/review/checks/guards/test_layout.py",
        "scripts/tests/cases/shared/benchmarks/test_bug_hunt.py",
        "scripts/tests/cases/shared/gate/test_code_changes.py",
        "scripts/tests/cases/shared/gate/test_scoped_selection.py",
        "scripts/tests/cases/shared/tools/test_trash_inventory.py",
        "scripts/tests/cases/shared/tools/maintenance/test_cleanup.py",
        "scripts/tests/cases/shared/tools/maintenance/test_rename_path.py",
        "scripts/tests/cases/suites/framework_updates.py",
        "scripts/tests/cases/suites/framework_updates_sources.py",
    }
)
# dated evidence records spell paths as they were recorded, so a later move does not rewrite history
EVIDENCE_PREFIXES = ("scripts/tests/notes/",)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    detail: str


def _relative(path: Path) -> str:
    try:
        return path.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return path.as_posix()


def _chain(node: ast.BinOp) -> tuple[ast.AST, list[str]] | None:
    """Flatten one outermost `/` chain to its root node and trailing string segments."""
    parts: list[str] = []
    pending: ast.AST = node
    while isinstance(pending, ast.BinOp) and isinstance(pending.op, ast.Div):
        if not isinstance(pending.right, ast.Constant) or not isinstance(pending.right.value, str):
            return None
        parts.insert(0, pending.right.value)
        pending = pending.left
    return pending, parts


def _outermost_chains(tree: ast.AST) -> list[ast.BinOp]:
    """Every top-level `/` chain in the tree (inner sub-chains are their parents' prefixes)."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Div):
            continue
        parent = parents.get(node)
        if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Div):
            continue
        found.append(node)
    return found


def _chains(tree: ast.AST) -> list[tuple[ast.AST, list[str], int]]:
    """Every outermost `/` chain as (root node, trailing string segments, line)."""
    found: list[tuple[ast.AST, list[str], int]] = []
    for node in _outermost_chains(tree):
        chain = _chain(node)
        if chain is not None:
            root, parts = chain
            found.append((root, parts, getattr(node, "lineno", 0)))
    return found


def joined_path_literals(tree: ast.AST) -> list[tuple[str, int]]:
    """Every `/`-joined chain of string literals, as a path and its line."""
    found: list[tuple[str, int]] = []
    for root, parts, line in _chains(tree):
        if isinstance(root, ast.Constant) and isinstance(root.value, str):
            parts = [root.value, *parts]
        if len(parts) >= 2:
            found.append(("/".join(parts), line))
    return found


def _literal_lines(relative: str, tree: ast.AST) -> list[Finding]:
    """String literals that spell a config-owned tree, docstrings included.

    A docstring is held to the same rule: naming the tree in prose is how the next reader copies the
    literal, so it says what lives there and leaves the path to its owner.
    """
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if OWNED_PATH.search(node.value) or TEXT_OWNED.search(node.value):
            found.append(Finding(relative, node.lineno, f"spells {node.value!r}; read it from project_config"))
    return found


def segmented_joins(tree: ast.AST) -> list[tuple[str, int]]:
    """Outermost `/`-joined chains off a config root, as joined segments and line.

    A join is segmented when two or more literal segments hang off an uppercase config
    attribute (`project_cfg.SCRIPTS_DIR / "review" / "registries" / "x.json"`): renaming the middle
    folder then means hunting every consumer that spelled it. One segment off a config root, a
    join off a `component(...)` accessor, and a join off `Path(__file__)` (the owner's own
    folder) are not segmented.
    """
    found: list[tuple[str, int]] = []
    for root, parts, line in _chains(tree):
        if len(parts) >= 2 and isinstance(root, ast.Attribute) and root.attr.isupper():
            found.append(("/".join(parts), line))
    return found


def load_segmented_baseline() -> dict[str, int]:
    """Accepted segmented-join counts per file. A file may keep its count and may not grow it."""
    path = project_cfg.SEGMENTED_JOINS_BASELINE
    if not path.is_file():
        return {}
    return dict(json.loads(path.read_text(encoding="utf-8")).get("files", {}))


def _segmented_lines(
    relative: str, tree: ast.AST, reported: set[int], baseline: dict[str, int] | None = None
) -> list[Finding]:
    """Segmented joins past the file's reviewed baseline count, one finding per excess join."""
    accepted = (load_segmented_baseline() if baseline is None else baseline).get(relative, 0)
    found = []
    for joined, line in segmented_joins(tree)[accepted:]:
        if line in reported:
            continue
        found.append(
            Finding(relative, line, f"spells {joined!r} segmented off a config root; own the path in project_config")
        )
    return found


def _joined_lines(relative: str, tree: ast.AST, reported: set[int]) -> list[Finding]:
    """Joined literals whose first segment is a config-owned tree, one finding per line."""
    found = []
    seen = set(reported)
    for joined, line in joined_path_literals(tree):
        if line in seen:
            continue
        segments = [part for part in re.split(r"[\\/]+", joined) if part]
        if len(segments) >= 2 and (segments[0] in OWNED_ROOTS or segments[0] == "scripts"):
            found.append(Finding(relative, line, f"spells {joined!r}; import the owning constant"))
            seen.add(line)
    return found


def _segmented_counts() -> dict[str, int]:
    """Segmented joins per file over the same scanned set `findings` walks."""
    counts: dict[str, int] = {}
    for path in maintained_files() + _code_files():
        if path.suffix.lower() != ".py":
            continue
        relative = _relative(path)
        if relative in OWNERS or relative in ALLOWED or relative in TEST_SUBJECTS:
            continue
        if path.name in {"project_config.py", "hardcoded_paths.py"} or relative.startswith(EVIDENCE_PREFIXES):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError):
            continue
        joins = segmented_joins(tree)
        if joins:
            counts[relative] = len(joins)
    return counts


def findings(paths: list[Path] | None = None) -> list[Finding]:
    """Every hand-spelled config-owned or machine path outside its owner."""
    checked: list[Finding] = []
    segmented_baseline = load_segmented_baseline()
    for path in maintained_files() + _code_files() if paths is None else paths:
        if path.suffix.lower() not in {".py", ".toml", ".yml", ".yaml", ".bat", ".json", *CODE_SUFFIXES}:
            continue
        relative = _relative(path)
        # a guard's own test spells the hostile path it proves is refused. That is the subject, not a copy
        if relative in OWNERS or relative in ALLOWED or relative in TEST_SUBJECTS or relative.endswith(".test.js"):
            continue
        if path.name in {"project_config.py", "hardcoded_paths.py"}:
            continue
        if relative.startswith(EVIDENCE_PREFIXES):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        checked.extend(_machine_findings(relative, text, path.suffix.lower()))
        owned, reported = [], set()
        if path.suffix.lower() == ".py":
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue
            owned = _literal_lines(relative, tree)
            reported = {item.line for item in owned}
            checked.extend(_joined_lines(relative, tree, reported))
            checked.extend(_segmented_lines(relative, tree, reported, segmented_baseline))
        else:
            owned, reported = _owned_lines(relative, text)
        checked.extend(owned)
    return checked


def _code_files() -> list[Path]:
    """Tracked JavaScript and TypeScript, which maintained_files does not walk.

    Git decides the set, so a vendored or generated tree the repository ignores is never read.
    """
    return [path for path in tracked_files() if path.suffix.lower() in CODE_SUFFIXES]


def _machine_findings(relative: str, text: str, suffix: str) -> list[Finding]:
    """A checkout root or home directory spelled literally in code.

    Prose may name one (`a scan of the checkout root`), so only a quoted literal counts, and only in code.
    """
    if suffix not in CODE_SUFFIXES:
        return []
    return [
        Finding(relative, number, "spells a machine path; derive it from the checkout instead")
        for number, line in enumerate(text.splitlines(), start=1)
        if MACHINE_PATH.search(line)
    ]


def _owned_lines(relative: str, text: str) -> tuple[list[Finding], set[int]]:
    """Lines of a non-Python file spelling a config-owned tree, plus their numbers."""
    found = [
        Finding(relative, number, "spells a config-owned tree; read it from project_config")
        for number, line in enumerate(text.splitlines(), start=1)
        if TEXT_OWNED.search(line)
    ]
    return found, {item.line for item in found}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--update-segmented",
        action="store_true",
        help="accept today's segmented-join counts into the reviewed baseline",
    )
    args = parser.parse_args(argv)
    if args.update_segmented:
        counts = _segmented_counts()
        project_cfg.SEGMENTED_JOINS_BASELINE.write_text(
            json.dumps({"files": dict(sorted(counts.items()))}, indent=1) + "\n", encoding="utf-8"
        )
        print(f"[OK] accepted {len(counts)} file(s), {sum(counts.values())} segmented join(s) into the baseline")
        return 0
    problems = findings()
    for finding in problems:
        print(f"[FAIL] {finding.path}:{finding.line}: {finding.detail}")
    if problems:
        print("[NEXT] read the path from project_config instead of spelling it")
        return 1
    print("[OK] no hand-spelled config-owned path")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
