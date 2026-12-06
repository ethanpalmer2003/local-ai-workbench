"""Write a CodeCharta `cc.json` of this repository's source tree, for the tree and dependency views.

CodeCharta reads one JSON file: a hierarchy of folders and files, each with metrics. `rloc` is a file's
real line count, which drives the tree-map area. `incoming` is how many tracked modules import it, which
drives the edge arrows in the dependency view.

The per-file metrics follow CodeCharta's own Unified Parser definitions, so its analysis views compare
this map to their own thresholds without a translation: `complexity`, `logic_complexity`,
`comment_lines`, `number_of_functions`, `long_method`, `long_parameter_list`, `excessive_comments` and
`comment_ratio`. The count of what makes a decision follows the parser's Python list: `if` and `elif`,
loops, `conditional_expression`, comprehensions, boolean operators, `case` patterns and `except`, plus
one per function definition. Import edges come from the same scan the type check uses.

Usage: `python -m scripts.review.lists.codecharta --write`, then load the reported path in the app.
"""

import argparse
import ast
import contextlib
import io
import json
import tokenize
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import tracked_files

OUTPUT = project_cfg.STATE_DIR / "generated" / "shared" / "codecharta" / "cc.json"
SUFFIXES = frozenset({".py", ".md", ".bat"})
# - evidence, vendors and caches are not source anyone reviews, so they stay out of the map
SKIP_ROOTS = frozenset({"runs", "data", "frameworks", "trash", "state", "graphify-out", ".venv", ".git"})
# - the parser's Python control-flow list. `elif` needs no node of its own: it is `If` inside `orelse`
DECISIONS = (
    ast.If,
    ast.IfExp,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.Match,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = (*FUNCTIONS, ast.ClassDef, ast.Module)
# - the parser's own smell thresholds, so a file this marks smells the same way in the app
LONG_METHOD_RLOC = 10
LONG_PARAMETER_LIST = 4
EXCESSIVE_COMMENTS = 10
NODE_TYPES = {
    "nodes": {
        "rloc": "absolute",
        "loc": "absolute",
        "incoming": "absolute",
        "complexity": "absolute",
        "logic_complexity": "absolute",
        "comment_lines": "absolute",
        "number_of_functions": "absolute",
        "long_method": "absolute",
        "long_parameter_list": "absolute",
        "excessive_comments": "absolute",
        "comment_ratio": "relative",
    }
}
DESCRIPTORS = {
    "rloc": {"title": "Real lines", "description": "Lines holding code, comments and blanks aside"},
    "loc": {"title": "Lines", "description": "Every line in the file"},
    "incoming": {"title": "Importers", "description": "Tracked modules that import this one"},
    "imports": {"title": "Imports", "description": "One tracked module importing another"},
    "complexity": {"title": "Complexity", "description": "Paths through the code, function definitions included"},
    "logic_complexity": {"title": "Logic complexity", "description": "Paths through the code, definitions aside"},
    "comment_lines": {"title": "Comments", "description": "Comment and docstring lines"},
    "number_of_functions": {"title": "Functions", "description": "Every def, async def and lambda bound to a name"},
    "long_method": {"title": "Long methods", "description": "Functions over 10 real lines"},
    "long_parameter_list": {"title": "Long parameter lists", "description": "Functions over 4 parameters"},
    "excessive_comments": {"title": "Excessive comments", "description": "1 when the file has over 10 comment lines"},
    "comment_ratio": {"title": "Comment ratio", "description": "Comment lines over real lines"},
}


def module_name(path: Path) -> str:
    """The dotted import name a Python file would be reached by, or empty for another suffix."""
    relative = path.relative_to(project_cfg.BASE_DIR).with_suffix("")
    parts = list(relative.parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def imports_of(path: Path) -> set[str]:
    """Every dotted name this file imports, so edges can be resolved to a tracked module."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def real_lines(source: str, comments: set[int]) -> int:
    """Lines holding at least one character that is neither blank nor a comment."""
    total = 0
    for number, line in enumerate(source.splitlines(), 1):
        if number in comments:
            continue
        if line.strip():
            total += 1
    return total


def comment_line_numbers(source: str, tree: ast.Module) -> set[int]:
    """Every line the parser calls a comment: a `#` comment or an unassigned string used as one."""
    lines: set[int] = set()
    with contextlib.suppress(tokenize.TokenError, IndentationError):
        lines.update(
            token.start[0]
            for token in tokenize.generate_tokens(io.StringIO(source).readline)
            if token.type == tokenize.COMMENT
        )
    # - the parser's Python rule: a docstring counts as a comment line, every line of it
    for node in ast.walk(tree):
        if not isinstance(node, SCOPES) or not node.body:
            continue
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            lines.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    return lines


def _function_spans(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [node for node in ast.walk(tree) if isinstance(node, FUNCTIONS)]


def complexity_metrics(source: str, tree: ast.Module) -> dict[str, Any]:
    """The per-file metrics CodeCharta's Unified Parser defines, so its views need no translation.

    `complexity` counts every path through the file, a function definition included. `logic_complexity`
    is the same count with the definitions left out. The three smell metrics use the parser's own
    thresholds, so a file this marks smells the same way in the app.
    """
    # - a definition is one more path into the file, so it lifts `complexity` and not `logic_complexity`
    decisions = sum(1 for node in ast.walk(tree) if isinstance(node, DECISIONS))
    definitions = len(_function_spans(tree))
    comments = comment_line_numbers(source, tree)
    rloc = real_lines(source, comments)
    loc = len(source.splitlines())
    # - the parser counts a lambda bound to a name as a function. A bare one adds only to complexity
    functions = definitions + sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign | ast.AnnAssign) and isinstance(node.value, ast.Lambda)
    )
    long_method = 0
    long_parameters = 0
    for node in _function_spans(tree):
        body_lines = set(range(node.lineno, (node.end_lineno or node.lineno) + 1))
        nested = {inner.lineno for inner in ast.walk(node) if isinstance(inner, FUNCTIONS) and inner is not node} | {
            inner.end_lineno or inner.lineno
            for inner in ast.walk(node)
            if isinstance(inner, FUNCTIONS) and inner is not node
        }
        body = {number for number in body_lines - comments if number not in nested}
        body = {number for number in body if source.splitlines()[number - 1].strip()}
        if len(body) > LONG_METHOD_RLOC:
            long_method += 1
        arguments = node.args
        count = len(arguments.posonlyargs) + len(arguments.args) + len(arguments.kwonlyargs)
        count += int(arguments.vararg is not None) + int(arguments.kwarg is not None)
        if count > LONG_PARAMETER_LIST:
            long_parameters += 1
    return {
        "loc": loc,
        "rloc": rloc,
        "complexity": decisions + definitions,
        "logic_complexity": decisions,
        "comment_lines": len(comments),
        "number_of_functions": functions,
        "long_method": long_method,
        "long_parameter_list": long_parameters,
        "excessive_comments": int(len(comments) > EXCESSIVE_COMMENTS),
        "comment_ratio": round(len(comments) / rloc, 2) if rloc else 0.0,
    }


def build() -> dict[str, Any]:
    """The tree, with a line count per file, an incoming count per module, and the import edges."""
    files = [
        path
        for path in tracked_files()
        if path.suffix in SUFFIXES
        and path.is_file()
        and path.relative_to(project_cfg.BASE_DIR).parts[0] not in SKIP_ROOTS
    ]
    by_module = {module_name(path): path for path in files if path.suffix == ".py"}
    incoming: dict[str, int] = dict.fromkeys(by_module, 0)
    edges: list[dict[str, Any]] = []
    for module_by_name, path in by_module.items():
        for imported in imports_of(path):
            target = next(
                (
                    candidate
                    for candidate in (imported, imported.rsplit(".", 1)[0])
                    if candidate in incoming and candidate != module_by_name
                ),
                None,
            )
            if target is None:
                continue
            incoming[target] += 1
            # - an edge names the two files by the path the viewer builds, so it resolves in the map
            edges.append(
                {
                    "fromNodeName": f"/root/{by_module[module_by_name].relative_to(project_cfg.BASE_DIR).as_posix()}",
                    "toNodeName": f"/root/{by_module[target].relative_to(project_cfg.BASE_DIR).as_posix()}",
                    "attributes": {"imports": 1},
                }
            )
    root: dict[str, Any] = {"name": "root", "type": "Folder", "children": []}
    for path in files:
        relative = path.relative_to(project_cfg.BASE_DIR)
        source = path.read_text(encoding="utf-8", errors="replace")
        metrics: dict[str, Any] = {"loc": len(source.splitlines())}
        if path.suffix == ".py":
            try:
                tree = ast.parse(source)
            except (SyntaxError, ValueError):
                tree = None
            if tree is not None:
                # - the parser's metrics carry `loc` and `rloc` too, so a Python file has one definition
                metrics.update(complexity_metrics(source, tree))
                metrics["incoming"] = incoming.get(module_name(path), 0)
        else:
            # - a document or a batch file no parser reads has only the line counts, so the tree map keeps it
            metrics["rloc"] = sum(1 for line in source.splitlines() if line.strip())
        _attach(root, relative.parts, {"name": path.name, "type": "File", "metrics": metrics})
    return {
        "projectName": project_cfg.BASE_DIR.name,
        "apiVersion": "1.3",
        "nodes": [root],
        "edges": edges,
        "attributeTypes": NODE_TYPES | {"edges": {"imports": "absolute"}},
        "attributeDescriptors": DESCRIPTORS,
    }


def _attach(folder: dict[str, Any], parts: tuple[str, ...], node: dict[str, Any]) -> None:
    """Add a file under its folder path, creating any folder that is not there yet."""
    if not parts:
        folder["children"].append(node)
        return
    head, rest = parts[0], parts[1:]
    children = folder["children"]
    child = next((c for c in children if c["name"] == head and c["type"] == "Folder"), None)
    if child is None:
        child = {"name": head, "type": "Folder", "children": []}
        children.append(child)
    _attach(child, rest, node)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write cc.json; without it, print the summary")
    args = parser.parse_args(argv)
    payload = build()
    files = sum(1 for node in _walk(payload["nodes"][0]) if node["type"] == "File")
    if args.write:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        print(f"[OK] {OUTPUT.relative_to(project_cfg.BASE_DIR)} ({files} files)")
        return 0
    print(f"{files} files; load {OUTPUT.relative_to(project_cfg.BASE_DIR)} after --write")
    return 0


def _walk(folder: dict[str, Any]) -> list[dict[str, Any]]:
    """Every node under a folder, depth first."""
    found = []
    for child in folder.get("children", []):
        found.append(child)
        if child["type"] == "Folder":
            found.extend(_walk(child))
    return found


if __name__ == "__main__":
    raise SystemExit(main())
