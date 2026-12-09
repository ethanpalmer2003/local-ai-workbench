"""Which changed paths carry a code change, answered from source rather than from text.

The commit-stage selector and the pre-push stage both ask this, so it lives here instead of inside either
caller. A `.py` edit that only touches comments, docstrings or layout is not a code change: `ast.parse`
drops comments and `_dump_without_docstrings` drops docstrings, so matching dumps mean no test can observe
the edit.

The two stages compare against different baselines, so the comparison source is a parameter. A push reads
the working copy against the upstream copy. A commit reads the index against `HEAD`, which is what it is
about to record: an unstaged edit to the same file cannot change the verdict.
"""

import ast
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.changes import head_texts, index_texts, upstream_texts
from scripts.shared.file_sets import GitError
from scripts.shared.import_graph import ast_parse_text_or_file


def python_code_changed(paths: list[str], root: Path | None = None) -> bool:
    """Whether any changed Python file carries a code change. A document or config path never counts.

    The pre-push stage asks this, so a push that only edits Markdown, a batch file or configuration runs
    nothing, as it always did, and a `.py` edit that only touches prose stays cheap as well.
    """
    # Filter first, so a prose-only push never pays for a git read.
    return bool(paths_with_code_changes([path for path in paths if path.endswith(".py")], root))


def paths_with_code_changes(paths: list[str], root: Path | None = None, *, staged: bool = False) -> list[str]:
    """The changed Python paths that carry a code change. A Python prose-only edit is left out.

    Only Python is judged here. A document, config or batch path is never returned, however it changed, so
    callers route those separately instead of reading a returned path as proof a test can see it. `staged`
    reads the index against `HEAD`, which is what a commit records. Without it the working copy is read
    against the upstream copy, which is what a push reviews.
    """
    python_paths = [path for path in paths if path.endswith(".py")]
    if not python_paths:
        return []
    base = root or project_cfg.BASE_DIR
    # A path that is gone from the tree cannot be compared against, and it is a change by definition.
    readable = [path for path in python_paths if (base / path).is_file()]
    if staged:
        return _staged_code_changes(python_paths, readable, root)
    # The upstream copies come from one git call for the whole set. A read that fails is no evidence, so
    # every path counts as a change then, which is the same answer a missing copy gives.
    try:
        previous = upstream_texts(readable, root)
    except GitError:
        previous = {}
    # One comparison per path. `previous.get(path)` is None for a path git had nothing to show for.
    return [path for path in python_paths if _code_changed_since_upstream(path, previous.get(path), root)]


def _staged_code_changes(paths: list[str], readable: list[str], root: Path | None) -> list[str]:
    """The commit-stage verdict: `HEAD`'s copy against the index's copy, so an unstaged edit cannot count.

    Both copies come from git, so the working tree is never read. A path the index no longer holds is a
    deletion, and a path absent from `readable` is not on disk, and both are a change. `paths` holds only
    Python paths, filtered by the caller.
    """
    try:
        before = head_texts(readable, root)
        after = index_texts(readable, root)
    except GitError:
        return list(paths)
    return [
        path
        for path in paths
        if path not in readable
        or path not in after
        or _code_changed_since_upstream(path, before.get(path), None, after[path])
    ]


# The single pair of trees behind the answer: the earlier copy against the current one.
def _code_changed_since_upstream(
    path: str, previous_source: str | None, root: Path | None = None, current_source: str | None = None
) -> bool:
    """Return whether a file's code differs from `previous_source`, comments, docstrings and layout aside.

    `current_source` is the text to compare against, or None to read the working copy from disk, which is
    the push-stage answer. True means a test can see the difference, which is how the selector reads it.
    Callers pass only Python paths. Anything else answers True here, and so does a file whose earlier copy
    is missing or empty: those count as real changes rather than invisible ones.
    """
    # Only Python source can be compared as a tree. Every other file is a real change by default.
    if not path.endswith(".py"):
        return True
    # `root` exists so a test can point this at a temporary repository. Production passes nothing.
    current = current_source if current_source is not None else (root or project_cfg.BASE_DIR) / path
    # A working copy that is no longer on disk cannot be compared, so it counts as a real change.
    if current is None or (isinstance(current, Path) and not current.is_file()):
        return True
    # Nothing to compare against: None when git answered nothing, "" when the earlier file is empty.
    if not previous_source:
        return True
    # The earlier copy as a tree: source text from git, or None when it is empty or unparsable.
    committed = ast_parse_text_or_file(previous_source)
    # The current copy as a tree, parsed the same way, so the comparison is tree against tree.
    working = ast_parse_text_or_file(current)
    # A copy that will not parse is a real change as well, since nothing can be ruled out.
    if committed is None or working is None:
        return True
    # `ast.parse` drops comments and `_dump_without_docstrings` drops docstrings, so the two dumps hold only
    # code, and different dumps mean a test can observe the edit.
    return _dump_without_docstrings(committed) != _dump_without_docstrings(working)


def _dump_without_docstrings(tree: ast.Module) -> str:
    """Return the AST dump of `tree` with its docstrings removed, mutating `tree` in place."""
    # The four node kinds that can own a docstring: the module, a class, a def and an async def.
    scopes = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    # `ast.walk` yields every node, including the ones nested inside functions and classes.
    for node in ast.walk(tree):
        # Skip other node kinds, and skip an empty body, which cannot begin with a string.
        if not isinstance(node, scopes) or not node.body:
            continue
        # A docstring is always the first statement of its body, never the second.
        if _is_docstring(node.body[0]):
            # Substitute `pass` when it was the only statement, so a docstring-only body compares equal to one
            # holding `pass`.
            node.body = node.body[1:] or [ast.Pass()]
    # `ast.dump` leaves out line and column numbers, which is why moving or reformatting code compares equal.
    return ast.dump(tree)


def _is_docstring(statement: ast.stmt) -> bool:
    """Whether a statement is a bare string, which is how a docstring is stored."""
    # A docstring is an expression statement whose value is a constant...
    if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Constant):
        return False
    # ...and that constant is a string, not a number or `None`.
    return isinstance(statement.value.value, str)
