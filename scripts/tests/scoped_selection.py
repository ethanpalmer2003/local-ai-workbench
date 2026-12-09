"""Select the test classes a local change can affect, using a bounded reverse import walk.

A class is kept when its module changed or imports a changed module within the walk. The full suite runs
for `--all`, a code change to a `FULL_TRIGGERS` file, a deleted Python file, or a branch with no upstream.
No classes run for a clean tree, an edit to comments, docstrings or layout only, or a change that
touches no Python module. The pre-push stage runs this selector over the unpushed range, after
`python_code_changed` in `shared/code_changes.py` skips a push that only edits comments or docstrings.

The baseline is the stage's, not this file's. A commit passes `staged=True` with `staged_since_head()`,
so it judges the index against `HEAD`: exactly what the commit records, and an unstaged edit to the same
file cannot widen it. A manual or push run compares the working tree against the upstream branch.

The walk starts at one hop (`REACH_DEPTH`) and keeps adding hops while the classes in reach stay under
`HOP_CLASS_CAP`, so a dependent a few imports away is included while it is cheap. A widely imported hub
stops at one hop and waits for an `--all` run or a manifest change.

Edges come from parsing source with `ast`. Nothing is imported. The graph only knows modules, so a
`.json`, template or config change selects nothing on its own, and dynamic imports and files reached
through `subprocess`, `runpy` or `open` are not tracked. An `--all` run covers all of these, and a
manifest change or a deleted Python file runs every class in either stage.
"""

import unittest
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.code_changes import paths_with_code_changes
from scripts.shared.file_sets import NoUpstreamError, changed_since_upstream
from scripts.shared.import_graph import (
    REACH_DEPTH,  # the floor: the changed module plus its direct importers
    ImportGraph,  # a directed graph of module -> the modules it imports
    find_affected_modules,  # walks that graph backwards, towards the importers
    import_graph,  # builds it from source in one pass
    module_names,  # changed paths -> module names, dropping everything else
)

# The files that decide what the suite is, and only when their code changes.
# `registry.py` lists the classes, `run.py` runs them, and this file holds the rule that picks from them.
FULL_TRIGGERS = {"scripts/tests/registry.py", "scripts/tests/run.py", "scripts/tests/scoped_selection.py"}

# A batch file names its module in text, so the graph cannot see the dependency. Any batch edit also
# selects the test that imports every module a batch names and asks each one for `--help`.
BATCH_LAUNCHER_TEST = "scripts.tests.cases.shared.gate.test_bat_launchers"

# The walk keeps adding hops while the classes in reach stay under this cap: measured over the tree, a hop
# adds a median of 0 and a mean of about 1 class, so the cap is what keeps a hub from costing a full run.
HOP_CLASS_CAP = 30


# Alias for a test class rather than one of its instances, which is what the scope passes around.
TestClass = type[unittest.TestCase]


# Frozen because a `Selection` is a read-only result returned to the runner.
@dataclass(frozen=True)
class Selection:
    """The classes to run, the ones skipped, and the reason for the selection."""

    kept: Sequence[TestClass]
    dropped: Sequence[TestClass]
    reason: str


def select_test_classes(
    test_classes: Sequence[TestClass],
    *,
    full: bool = False,
    change_set: list[str] | None = None,
    root: Path | None = None,
    staged: bool = False,
) -> Selection:
    """Partition `test_classes` into kept and dropped test classes for the current change set."""
    if full:
        return Selection(test_classes, (), "--all given, every class ran")
    if change_set is None:
        # The manual and push-stage baseline: the working tree against `HEAD`, plus commits upstream lacks.
        try:
            changed = changed_since_upstream(root)
        except NoUpstreamError:
            # No baseline to compare against, so every class runs.
            return Selection(test_classes, (), "no upstream ref, every class ran")
    else:
        changed = change_set
    # Empty list means a clean tree. A missing upstream was handled above.
    if not changed:
        return Selection((), test_classes, "no paths changed, nothing ran")
    # Two questions, kept apart. `python_code_changes` answers whether any Python tree changed, judged by
    # `paths_with_code_changes` over the Python paths alone. Batch paths are routed from the change set
    # itself, because a `.bat` edit names its module in text and the graph cannot see it. A document or
    # config path answers neither question and runs nothing on its own. A commit compares `HEAD` against
    # the index, so an unstaged edit to the same file cannot change the verdict.
    python_paths = [path for path in changed if path.endswith(".py")]
    python_code_changes = paths_with_code_changes(python_paths, root, staged=staged)
    batches = [path for path in changed if path.endswith(".bat")]
    if not python_code_changes and not batches:
        return _nothing_ran(changed, python_paths, test_classes)

    # Checked after `paths_with_code_changes`, so a comment edit inside `run.py` still runs nothing.
    triggers = FULL_TRIGGERS.intersection(python_code_changes)
    if triggers:
        first = min(triggers)
        return Selection(test_classes, (), f"manifest change: {first}, every class ran")

    # A deleted file is absent from the graph, so nothing links its importers to it and they would be missed.
    if _module_deleted(python_code_changes, root):
        return Selection(test_classes, (), "Python file deleted, every class ran")

    # Non-Python files (docs, configs) and `.py` files outside `scripts/` do not map to modules. The
    # module check stays the owner of that question: `module_names` drops every path it cannot name.
    changed_modules = module_names(python_code_changes)
    # Any batch edit also selects the test that imports every module a batch names and asks each one for `--help`.
    if batches:
        changed_modules.add(BATCH_LAUNCHER_TEST)
    if not changed_modules:
        return Selection((), test_classes, "non-module change only, nothing ran")

    # One pass over the tree: every module name mapped to the modules it imports, parsed from source.
    edges = import_graph(root)
    depth, reachable = _depth_and_reach(edges, changed_modules, test_classes)

    reason = _reach_reason(edges, reachable, changed, python_code_changes, batches, depth)
    return _build_selection(test_classes, reachable, reason)


def _nothing_ran(changed: list[str], python_paths: list[str], test_classes: Sequence[TestClass]) -> Selection:
    """The empty selection for a change with no Python code change and no batch edit."""
    # - a pure Python set whose trees did not move is a prose edit. Anything beside it is a non-module path
    if python_paths and len(python_paths) == len(changed):
        return Selection((), test_classes, "Python prose change only, nothing ran")
    return Selection((), test_classes, "non-module change only, nothing ran")


def _depth_and_reach(
    edges: ImportGraph, changed_modules: set[str], test_classes: Sequence[TestClass]
) -> tuple[int, set[str]]:
    """The deepest reach whose classes stay under `HOP_CLASS_CAP`, stopping when no hop adds a module."""
    depth = REACH_DEPTH
    reachable = find_affected_modules(edges, changed_modules, depth=depth)
    while True:
        deeper = find_affected_modules(edges, changed_modules, depth=depth + 1)
        # No new modules at `depth + 1` means the walk reached every dependent in the graph.
        if deeper == reachable:
            return depth, reachable
        if sum(1 for test_class in test_classes if test_class.__module__ in deeper) > HOP_CLASS_CAP:
            return depth, reachable
        depth, reachable = depth + 1, deeper


def _build_selection(test_classes: Sequence[TestClass], reachable: set[str], reason: str) -> Selection:
    """Split `test_classes` into kept and dropped sets by checking whether each class's module was reached."""
    # Match each test class by the module it is defined in.
    kept = tuple(test_class for test_class in test_classes if test_class.__module__ in reachable)
    dropped = tuple(test_class for test_class in test_classes if test_class.__module__ not in reachable)
    return Selection(kept=kept, dropped=dropped, reason=reason)


def _module_deleted(paths: list[str], root: Path | None) -> bool:
    """Whether any changed Python file is missing on disk, which hides its importers from the graph."""
    base = root or project_cfg.BASE_DIR
    return any(path.endswith(".py") and not (base / path).is_file() for path in paths)


def _reach_reason(
    edges: ImportGraph,
    reachable: set[str],
    changed: list[str],
    python_code_changes: list[str],
    batches: list[str] | None = None,
    depth: int = REACH_DEPTH,
) -> str:
    """Format the selection summary, noting any changed paths that do not map to a module or batch test."""
    # A path is represented when its Python code names a module, or it is a batch path. Document and config
    # paths judge nothing here, so each one counts as outside the graph. A Python prose-only path was judged
    # and dropped by the tree comparison, so it does not count.
    represented = {path for path in python_code_changes if module_names([path])} | set(batches or ())
    judged = set(python_code_changes) | set(batches or ()) | {path for path in changed if not path.endswith(".py")}
    ignored = len(judged - represented)
    detail = f" ({ignored} path(s) outside the module graph ignored)" if ignored else ""
    note = "; batch edit runs the launcher test" if batches else ""
    hops = f"; {depth} hops" if depth != REACH_DEPTH else ""
    return f"Python module change. {len(reachable)} of {len(edges)} modules reachable{detail}{note}{hops}"
