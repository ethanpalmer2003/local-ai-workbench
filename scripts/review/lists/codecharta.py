"""Write a CodeCharta `cc.json` of this repository's source tree, for the tree and dependency views.

CodeCharta reads one JSON file: a hierarchy of folders and files, each with metrics. `rloc` is a file's
line count, which drives the tree-map area. `incoming` is how many tracked modules import it, which
drives the edge arrows in the dependency view. The suspicious-metrics view also wants the complexity set
below, so a Python file carries `mcc`, `functions`, `comment_lines`, `complexity` and `sonar_complexity`
as well. Import edges come from the same scan the type check uses.

Usage: `python -m scripts.review.lists.codecharta --write`, then load the reported path in the app.
"""

import argparse
import ast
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
# - what a decision costs, which is the cyclomatic count every tool agrees on
DECISIONS = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.Assert)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = (*FUNCTIONS, ast.ClassDef, ast.Module)
# - every node metric is an absolute count, so CodeCharta never divides one by another
NODE_TYPES = {
    "nodes": {
        "rloc": "absolute",
        "incoming": "absolute",
        "mcc": "absolute",
        "functions": "absolute",
        "comment_lines": "absolute",
        "complexity": "absolute",
        "sonar_complexity": "absolute",
    }
}
DESCRIPTORS = {
    "rloc": {"title": "Lines", "description": "File length in lines"},
    "incoming": {"title": "Importers", "description": "Tracked modules that import this one"},
    "imports": {"title": "Imports", "description": "One tracked module importing another"},
    "mcc": {"title": "Cyclomatic", "description": "Decisions plus one, the repo-wide total"},
    "functions": {"title": "Functions", "description": "Every def and async def in the file"},
    "comment_lines": {"title": "Comments", "description": "Comment and docstring lines"},
    "complexity": {"title": "Complexity", "description": "Decisions scaled against file length, 0 to 100"},
    "sonar_complexity": {"title": "Sonar complexity", "description": "Decisions times three, capped at 100"},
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


def complexity_metrics(source: str, tree: ast.Module) -> dict[str, int]:
    """The complexity set CodeCharta's suspicious-metrics view reads.

    `mcc` is the repo-wide cyclomatic total, `functions` how many `def`s the file holds, `comment_lines`
    the comment and docstring lines. `complexity` and `sonar_complexity` scale the same count to a
    0-100 band so a tree map colors by cost rather than by raw size.
    """
    decisions = 1 + sum(1 for node in ast.walk(tree) if isinstance(node, DECISIONS))
    decisions += sum(len(node.handlers) for node in ast.walk(tree) if isinstance(node, ast.Try))
    decisions += sum(len(node.cases) - 1 for node in ast.walk(tree) if isinstance(node, ast.Match))
    functions = sum(1 for node in ast.walk(tree) if isinstance(node, FUNCTIONS))
    lines = len(source.splitlines()) or 1
    comments = 0
    try:
        comments = sum(
            1 for token in tokenize.generate_tokens(io.StringIO(source).readline) if token.type == tokenize.COMMENT
        )
    except (tokenize.TokenError, IndentationError):
        comments = 0
    for node in ast.walk(tree):
        if not isinstance(node, SCOPES) or not node.body:
            continue
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            comments += (first.end_lineno or first.lineno) - first.lineno + 1
    return {
        "mcc": decisions,
        "functions": functions,
        "comment_lines": comments,
        # - the Sonar band: a file at 25 decisions is not twice as costly as one at 12, it is worse
        "complexity": min(100, round(100 * decisions / (decisions + lines))),
        "sonar_complexity": min(100, decisions * 3),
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
        metrics: dict[str, int] = {"rloc": len(source.splitlines())}
        if path.suffix == ".py":
            metrics["incoming"] = incoming.get(module_name(path), 0)
            try:
                tree = ast.parse(source)
            except (SyntaxError, ValueError):
                tree = None
            if tree is not None:
                metrics.update(complexity_metrics(source, tree))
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
