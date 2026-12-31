"""Select the test classes a local change can affect through a bounded reverse import walk."""

import re
import unittest
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.code_changes import TextSources, _paths_with_code_changes, _top_level_symbol_changes
from scripts.shared.file_sets import NoUpstreamError, changed_since_head, changed_since_upstream, staged_since_head
from scripts.shared.import_graph import REACH_DEPTH, ImportGraph, _find_affected_modules, _module_names, import_graph
from scripts.tests.registry import test_module, test_qualname

FULL_TRIGGERS: frozenset[str] = frozenset()
MANIFEST_TRIGGERS = frozenset(
    {"scripts/tests/registry.py", "scripts/tests/run.py", "scripts/tests/scoped_selection.py"}
)
MANIFEST_TEST_MODULES = frozenset(
    {
        "scripts.tests.cases.shared.gate.test_gate_entry",
        "scripts.tests.cases.shared.gate.test_scoped_selection",
        "scripts.tests.cases.shared.regression.test_boundaries",
    }
)

BATCH_LAUNCHER_TEST = "scripts.tests.cases.shared.gate.test_bat_launchers"
BUG_HUNT_TEST = "scripts.tests.cases.shared.benchmarks.test_bug_hunt"
BUG_TARGET_PATHS = frozenset(
    {"scripts/shared/io/staleness.py", "scripts/launchers/shared/services/service_lifecycle.py"}
)
ENTRY_HELP_TEST = "scripts.tests.cases.review.test_entry_help"
ENTRY_HELP_ROOTS = ("scripts/benchmarks/", "scripts/launchers/", "scripts/download/")

HOP_CLASS_CAP = 30

MODES = ("full", "unpushed", "uncommitted", "staged")


TestClass = type[unittest.TestCase]


TestGraph = Callable[[Path | None], ImportGraph]
ChangeReader = Callable[[Path | None], list[str]]
CodeChangeReader = Callable[..., list[str]]


@dataclass(frozen=True)
class SelectionSeams:
    """Optional change-set providers for one selection call."""

    changed_since_upstream: ChangeReader | None = None
    changed_since_head: ChangeReader | None = None
    staged_since_head: ChangeReader | None = None
    paths_with_code_changes: CodeChangeReader | None = None
    text_sources: TextSources | None = None
    import_graph: TestGraph | None = None
    hop_class_cap: int | None = None


@dataclass(frozen=True)
class Selection:
    """The classes to run, the ones skipped, and the reason for the selection."""

    kept: Sequence[TestClass]
    dropped: Sequence[TestClass]
    reason: str


def _seams(seams: SelectionSeams | None) -> SelectionSeams:
    return SelectionSeams() if seams is None else seams


def select_test_classes(
    test_classes: Sequence[TestClass],
    full: bool = False,
    change_set: list[str] | None = None,
    root: Path | None = None,
    staged: bool = False,
    mode: str | None = None,
    *,
    seams: SelectionSeams | None = None,
) -> Selection:
    """Partition `test_classes` into kept and dropped test classes for the current change set."""
    active = _seams(seams)
    initial = _initial_set(
        test_classes, full=full, change_set=change_set, root=root, staged=staged, mode=mode, seams=active
    )
    if isinstance(initial, Selection):
        return initial
    changed, staged = initial
    if not changed:
        return Selection((), test_classes, "no paths changed, nothing ran")
    python_paths = [path for path in changed if path.endswith(".py")]
    classify = _paths_with_code_changes if active.paths_with_code_changes is None else active.paths_with_code_changes
    python_code_changes = classify(python_paths, root, staged=staged)
    batches = [path for path in changed if path.endswith((".bat", ".sh"))]
    if not python_code_changes and not batches:
        return _nothing_ran(changed, python_paths, test_classes)

    manifest = _manifest_selection(test_classes, python_code_changes)
    if manifest is not None:
        return manifest

    bug_targets = [path for path in python_code_changes if path in BUG_TARGET_PATHS]
    entry_edits = [path for path in python_code_changes if path.startswith(ENTRY_HELP_ROOTS)]
    if not _module_names(python_code_changes) and not batches:
        return Selection((), test_classes, "non-module change only, nothing ran")

    graph_builder = import_graph if active.import_graph is None else active.import_graph
    edges = graph_builder(root)
    cap = HOP_CLASS_CAP if active.hop_class_cap is None else active.hop_class_cap
    symbols = _top_level_symbol_changes(python_code_changes, root, staged, sources=active.text_sources)
    changed_modules, narrowed = _selection_modules(
        python_code_changes, symbols, edges, root, {test_module(item) for item in test_classes}
    )
    changed_modules = _with_forced_modules(changed_modules, batches, bug_targets, entry_edits)
    if not changed_modules:
        return Selection((), test_classes, "symbol change: no test references the changed symbols")
    depth, reachable = _narrowed_reach(edges, changed_modules, test_classes, cap, narrowed)

    reason = _reach_reason(
        edges,
        reachable,
        changed,
        python_code_changes,
        batches,
        depth,
        bug_targets=bug_targets,
        entry_edits=entry_edits,
        symbol_scope=narrowed,
    )
    return _build_selection(test_classes, reachable, reason)


def _initial_set(
    test_classes: Sequence[TestClass],
    full: bool,
    change_set: list[str] | None,
    root: Path | None,
    staged: bool,
    mode: str | None,
    *,
    seams: SelectionSeams,
) -> Selection | tuple[list[str], bool]:
    """The change set a selection starts from, or the finished selection when no set is needed.

    The manual and push-stage baseline: the working tree against `HEAD`, plus commits upstream lacks.

    No baseline to compare against, so every class runs.
    """
    if mode is not None and mode not in MODES:
        raise ValueError(f"unknown selection mode: {mode}")
    if full or mode == "full":
        return Selection(
            test_classes, (), "full mode, every class ran" if mode == "full" else "--all given, every class ran"
        )
    if change_set is not None:
        return change_set, staged
    if mode is not None:
        resolved, staged = _change_set_for_mode(mode, root, seams)
        if resolved is None:
            return Selection((), test_classes, "no upstream ref, nothing ran")
        return resolved, staged
    read = changed_since_upstream if seams.changed_since_upstream is None else seams.changed_since_upstream
    try:
        return read(root), False
    except NoUpstreamError:
        return Selection((), test_classes, "no upstream ref, nothing ran")


def _change_set_for_mode(mode: str, root: Path | None, seams: SelectionSeams) -> tuple[list[str] | None, bool]:
    """The change set and staged reading one broadness mode selects. None means no baseline exists."""
    if mode == "staged":
        read = staged_since_head if seams.staged_since_head is None else seams.staged_since_head
        return read(root), True
    if mode == "uncommitted":
        read = changed_since_head if seams.changed_since_head is None else seams.changed_since_head
        return read(root), False
    read = changed_since_upstream if seams.changed_since_upstream is None else seams.changed_since_upstream
    try:
        return read(root), False
    except NoUpstreamError:
        return None, False


def _manifest_selection(test_classes: Sequence[TestClass], python_code_changes: list[str]) -> Selection | None:
    """The forced selection for a suite manifest change, or None for an ordinary change."""
    triggers = FULL_TRIGGERS.intersection(python_code_changes)
    if triggers:
        return Selection(test_classes, (), f"manifest change: {min(triggers)}, every class ran")
    manifest = MANIFEST_TRIGGERS.intersection(python_code_changes)
    if not manifest:
        return None
    forced = {
        test_module(test_class) for test_class in test_classes if test_module(test_class) in MANIFEST_TEST_MODULES
    }
    if not forced:
        return None
    return _build_selection(test_classes, forced, f"manifest change: {min(manifest)}, manifest tests ran")


def _nothing_ran(changed: list[str], python_paths: list[str], test_classes: Sequence[TestClass]) -> Selection:
    """The empty selection for a change with no Python code change and no batch edit.

    a pure Python set whose trees did not move is a prose edit.
    Anything beside it is a non-module path
    """
    if python_paths and len(python_paths) == len(changed):
        return Selection((), test_classes, "Python prose change only, nothing ran")
    return Selection((), test_classes, "non-module change only, nothing ran")


def _depth_and_reach(
    edges: ImportGraph, changed_modules: set[str], test_classes: Sequence[TestClass], cap: int = HOP_CLASS_CAP
) -> tuple[int, set[str]]:
    """The deepest reach whose classes stay under `HOP_CLASS_CAP`, stopping when no hop adds a module.

    No new modules at `depth + 1` means the walk reached every dependent in the graph.
    """
    depth = REACH_DEPTH
    reachable = _find_affected_modules(edges, changed_modules, depth=depth)
    while True:
        deeper = _find_affected_modules(edges, changed_modules, depth=depth + 1)
        if deeper == reachable:
            return depth, reachable
        if sum(1 for test_class in test_classes if test_module(test_class) in deeper) > cap:
            return depth, reachable
        depth, reachable = depth + 1, deeper


def affected_class_names(
    test_classes: Sequence[TestClass],
    paths: list[str],
    root: Path | None = None,
    *,
    seams: SelectionSeams | None = None,
) -> set[str]:
    """Class names a raw path set can reach, without comparing source content.

    Later unpushed commits use this to invalidate an earlier green suite stamp. Manifest edits force
    their manifest test modules. a deleted path never expands the selection to every class. Non-Python
    and non-batch paths reach no class on their own.
    """
    active = _seams(seams)
    graph_builder = import_graph if active.import_graph is None else active.import_graph
    cap = HOP_CLASS_CAP if active.hop_class_cap is None else active.hop_class_cap
    python_paths = [path for path in paths if path.endswith(".py")]
    batches = [path for path in paths if path.endswith((".bat", ".sh"))]
    if any(path in FULL_TRIGGERS for path in python_paths):
        return {f"{test_module(item)}.{test_qualname(item)}" for item in test_classes}
    if any(path in MANIFEST_TRIGGERS for path in python_paths):
        return {
            f"{test_module(item)}.{test_qualname(item)}"
            for item in test_classes
            if test_module(item) in MANIFEST_TEST_MODULES
        }
    changed_modules = _module_names(python_paths)
    if batches:
        changed_modules.add(BATCH_LAUNCHER_TEST)
    if any(path in BUG_TARGET_PATHS for path in python_paths):
        changed_modules.add(BUG_HUNT_TEST)
    if any(path.startswith(ENTRY_HELP_ROOTS) for path in python_paths):
        changed_modules.add(ENTRY_HELP_TEST)
    if not changed_modules:
        return set()
    _, reachable = _depth_and_reach(graph_builder(root), changed_modules, test_classes, cap)
    return {f"{test_module(item)}.{test_qualname(item)}" for item in test_classes if test_module(item) in reachable}


def _with_forced_modules(
    modules: set[str], batches: list[str], bug_targets: list[str], entry_edits: list[str]
) -> set[str]:
    """Add the special test modules a batch, bug target or entry edit always reaches."""
    if batches:
        modules.add(BATCH_LAUNCHER_TEST)
    if bug_targets:
        modules.add(BUG_HUNT_TEST)
    if entry_edits:
        modules.add(ENTRY_HELP_TEST)
    return modules


def _narrowed_reach(
    edges: ImportGraph, modules: set[str], test_classes: Sequence[TestClass], cap: int, narrowed: bool
) -> tuple[int, set[str]]:
    """Reach direct tests for symbol changes. keep the bounded module walk for structural changes."""
    if not narrowed:
        return _depth_and_reach(edges, modules, test_classes, cap)
    return REACH_DEPTH, _find_affected_modules(edges, modules, depth=REACH_DEPTH)


def _selection_modules(
    python_paths: list[str],
    changes: dict[str, set[str] | None],
    edges: ImportGraph,
    root: Path | None,
    test_modules: set[str],
) -> tuple[set[str], bool]:
    """Modules to start from, narrowed to users of changed symbols when every change is analyzable."""
    modules: set[str] = set()
    narrowed = True
    for path in python_paths:
        names = _module_names([path])
        if not names:
            continue
        module = next(iter(names))
        symbols = changes.get(path)
        if symbols:
            references = _reference_modules(edges, symbols, root, exclude={module}, source=module)
            if references:
                modules.update(references)
            elif module in test_modules:
                modules.add(module)
        else:
            modules.add(module)
            narrowed = False
    return modules, narrowed and bool(modules)


def _module_path(module: str, root: Path | None) -> Path | None:
    """The source file for one dotted module name, when it exists."""
    base = project_cfg.BASE_DIR if root is None else root
    parts = module.split(".")
    path = base.joinpath(*parts).with_suffix(".py")
    if path.is_file():
        return path
    init = base.joinpath(*parts, "__init__.py")
    return init if init.is_file() else None


def _reference_modules(
    edges: ImportGraph, symbols: set[str], root: Path | None, *, exclude: set[str], source: str | None = None
) -> set[str]:
    """Modules that import the source and name a changed symbol, excluding the source itself."""
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(name) for name in sorted(symbols)) + r")\b")
    found: set[str] = set()
    for module in edges.nodes:
        if module in exclude or (source is not None and source not in edges.successors(module)):
            continue
        path = _module_path(module, root)
        if path is None:
            continue
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if pattern.search(source):
            found.add(module)
    return found


def _build_selection(test_classes: Sequence[TestClass], reachable: set[str], reason: str) -> Selection:
    """Split `test_classes` into kept and dropped sets by checking whether each class's module was reached.

    Match each test class by the module it is defined in.
    """
    kept = tuple(test_class for test_class in test_classes if test_module(test_class) in reachable)
    dropped = tuple(test_class for test_class in test_classes if test_module(test_class) not in reachable)
    return Selection(kept=kept, dropped=dropped, reason=reason)


def _reach_reason(
    edges: ImportGraph,
    reachable: set[str],
    changed: list[str],
    python_code_changes: list[str],
    batches: list[str] | None = None,
    depth: int = REACH_DEPTH,
    bug_targets: list[str] | None = None,
    entry_edits: list[str] | None = None,
    symbol_scope: bool = False,
) -> str:
    """Format the selection summary, noting any changed paths that do not map to a module or batch test.

    A path is represented when its Python code names a module, or it is a batch path. Document and config
    paths judge nothing here, so each one counts as outside the graph. A Python prose-only path was judged
    and dropped by the tree comparison, so it does not count.
    """
    represented = {path for path in python_code_changes if _module_names([path])} | set(batches or ())
    judged = set(python_code_changes) | set(batches or ()) | {path for path in changed if not path.endswith(".py")}
    ignored = len(judged - represented)
    detail = f" ({ignored} path(s) outside the module graph ignored)" if ignored else ""
    note = "; batch edit runs the launcher test" if batches else ""
    note += "; bug target change runs the bug-hunt test" if bug_targets else ""
    note += "; entry edit runs the entry-help test" if entry_edits else ""
    hops = f"; {depth} hops" if depth != REACH_DEPTH else ""
    label = "Python symbol change" if symbol_scope else "Python module change"
    return f"{label}. {len(reachable)} of {len(edges)} modules reachable{detail}{note}{hops}"
