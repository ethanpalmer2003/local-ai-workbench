"""Select the test classes a local change can affect, using a bounded reverse import walk.

A class is kept when its module changed or imports a changed module within the walk. The full suite runs
for `--all`, a code change to a `FULL_TRIGGERS` file, a deleted Python file, or a branch with no upstream.
No classes run for a clean tree, an edit to comments, docstrings or layout only, or a change that
touches no Python module. An explicit `--push --all` run uses this selector over the unpushed range,
after `python_code_changed` in `shared/code_changes.py` skips a push that only edits comments or
docstrings. Normal pushes skip the suite, and the due pre-push run keeps every class.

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

A per-class input-hash cache was considered and rejected on 2026-12-10. It would save mainly the
full-suite run, which this selector plus push reuse already bound, while dynamic imports, fixture
reads, ports and environment stay invisible to the graph and risk false green skips. Revisit only
if a full suite passes about 3-4 minutes or this selector misses a class in practice.
"""

import unittest
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.code_changes import paths_with_code_changes
from scripts.shared.file_sets import NoUpstreamError, changed_since_head, changed_since_upstream, staged_since_head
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
BUG_HUNT_TEST = "scripts.tests.cases.shared.benchmarks.test_bug_hunt"
# A bug-hunt target is named by a path string in bugs.py and edited in a copy by exact text, so the import
# graph cannot see it. An edit to a target also selects the bug-hunt test. test_bug_hunt holds this table
# equal to the Bug.path values it runs, so a new target cannot drift from the table.
BUG_TARGET_PATHS = frozenset({"scripts/shared/staleness.py", "scripts/launchers/shared/services/service_lifecycle.py"})
# The entry-help census reads every __main__ module under these roots by text, so the graph cannot see it.
# An edit inside a root also selects it, for the same reason a batch edit selects the launcher test.
ENTRY_HELP_TEST = "scripts.tests.cases.review.test_entry_help"
ENTRY_HELP_ROOTS = ("scripts/benchmarks/", "scripts/launchers/", "scripts/download/")

# The walk keeps adding hops while the classes in reach stay under this cap: measured over the tree, a hop
# adds a median of 0 and a mean of about 1 class, so the cap is what keeps a hub from costing a full run.
HOP_CLASS_CAP = 30

# How broad a selection reaches, named instead of inferred from the caller. `full` runs every class.
# `unpushed` reads working tree plus commits upstream lacks. `uncommitted` reads working tree, index and
# untracked paths against `HEAD`. `staged` reads the index against `HEAD`, which is what a commit records.
MODES = ("full", "unpushed", "uncommitted", "staged")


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
    mode: str | None = None,
) -> Selection:
    """Partition `test_classes` into kept and dropped test classes for the current change set.

    `mode` names the broadness explicitly and resolves its own change set when none is passed. The hooks
    map `--commit` to `staged` and `--push` to `unpushed` at the runner, so the stage flags stay the
    contract and the modes stay the selector's.
    """
    initial = _initial_set(test_classes, full=full, change_set=change_set, root=root, staged=staged, mode=mode)
    if isinstance(initial, Selection):
        return initial
    changed, staged = initial
    # Empty list means a clean tree. A missing upstream was handled by the mode resolution.
    if not changed:
        return Selection((), test_classes, "no paths changed, nothing ran")
    # Two questions, kept apart. `python_code_changes` answers whether any Python tree changed, judged by
    # `paths_with_code_changes` over the Python paths alone. Batch paths are routed from the change set
    # itself, because a batch or shell mirror edit names its module in text and the graph cannot see it. A document or
    # config path answers neither question and runs nothing on its own. A commit compares `HEAD` against
    # the index, so an unstaged edit to the same file cannot change the verdict.
    python_paths = [path for path in changed if path.endswith(".py")]
    python_code_changes = paths_with_code_changes(python_paths, root, staged=staged)
    batches = [path for path in changed if path.endswith((".bat", ".sh"))]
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
    # Any bug-hunt target edit also selects the bug-hunt test, whose targets the graph cannot see.
    bug_targets = [path for path in python_code_changes if path in BUG_TARGET_PATHS]
    if bug_targets:
        changed_modules.add(BUG_HUNT_TEST)
    entry_edits = [path for path in python_code_changes if path.startswith(ENTRY_HELP_ROOTS)]
    if entry_edits:
        changed_modules.add(ENTRY_HELP_TEST)
    if not changed_modules:
        return Selection((), test_classes, "non-module change only, nothing ran")

    # One pass over the tree: every module name mapped to the modules it imports, parsed from source.
    edges = import_graph(root)
    depth, reachable = _depth_and_reach(edges, changed_modules, test_classes)

    reason = _reach_reason(
        edges, reachable, changed, python_code_changes, batches, depth, bug_targets=bug_targets, entry_edits=entry_edits
    )
    return _build_selection(test_classes, reachable, reason)


def _initial_set(
    test_classes: Sequence[TestClass],
    *,
    full: bool,
    change_set: list[str] | None,
    root: Path | None,
    staged: bool,
    mode: str | None,
) -> Selection | tuple[list[str], bool]:
    """The change set a selection starts from, or the finished selection when no set is needed."""
    if mode is not None and mode not in MODES:
        raise ValueError(f"unknown selection mode: {mode}")
    if full or mode == "full":
        return Selection(
            test_classes, (), "full mode, every class ran" if mode == "full" else "--all given, every class ran"
        )
    if change_set is not None:
        return change_set, staged
    if mode is not None:
        resolved, staged = _change_set_for_mode(mode, root)
        if resolved is None:
            return Selection(test_classes, (), "no upstream ref, every class ran")
        return resolved, staged
    # The manual and push-stage baseline: the working tree against `HEAD`, plus commits upstream lacks.
    try:
        return changed_since_upstream(root), False
    except NoUpstreamError:
        # No baseline to compare against, so every class runs.
        return Selection(test_classes, (), "no upstream ref, every class ran")


def _change_set_for_mode(mode: str, root: Path | None) -> tuple[list[str] | None, bool]:
    """The change set and staged reading one broadness mode selects. None means no baseline exists."""
    if mode == "staged":
        return staged_since_head(root), True
    if mode == "uncommitted":
        return changed_since_head(root), False
    try:
        return changed_since_upstream(root), False
    except NoUpstreamError:
        return None, False


def _nothing_ran(changed: list[str], python_paths: list[str], test_classes: Sequence[TestClass]) -> Selection:
    """The empty selection for a change with no Python code change and no batch edit."""
    # a pure Python set whose trees did not move is a prose edit. Anything beside it is a non-module path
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


def affected_class_names(test_classes: Sequence[TestClass], paths: list[str], *, root: Path | None = None) -> set[str]:
    """Class names a raw path set can reach, without comparing source content.

    Later unpushed commits use this to invalidate an earlier green suite stamp. Any manifest edit or
    deleted Python path keeps every class, matching the selector's conservative rules. Non-Python and
    non-batch paths reach no class on their own.
    """
    python_paths = [path for path in paths if path.endswith(".py")]
    batches = [path for path in paths if path.endswith((".bat", ".sh"))]
    if any(path in FULL_TRIGGERS for path in python_paths) or _module_deleted(python_paths, root):
        return {f"{item.__module__}.{item.__qualname__}" for item in test_classes}
    changed_modules = module_names(python_paths)
    if batches:
        changed_modules.add(BATCH_LAUNCHER_TEST)
    if any(path in BUG_TARGET_PATHS for path in python_paths):
        changed_modules.add(BUG_HUNT_TEST)
    if any(path.startswith(ENTRY_HELP_ROOTS) for path in python_paths):
        changed_modules.add(ENTRY_HELP_TEST)
    if not changed_modules:
        return set()
    _, reachable = _depth_and_reach(import_graph(root), changed_modules, test_classes)
    return {f"{item.__module__}.{item.__qualname__}" for item in test_classes if item.__module__ in reachable}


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
    bug_targets: list[str] | None = None,
    entry_edits: list[str] | None = None,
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
    note += "; bug target change runs the bug-hunt test" if bug_targets else ""
    note += "; entry edit runs the entry-help test" if entry_edits else ""
    hops = f"; {depth} hops" if depth != REACH_DEPTH else ""
    return f"Python module change. {len(reachable)} of {len(edges)} modules reachable{detail}{note}{hops}"
