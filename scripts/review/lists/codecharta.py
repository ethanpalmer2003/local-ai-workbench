"""Write a CodeCharta `cc.json` of this repository's source tree, for the tree and dependency views.

CodeCharta reads one JSON file: a hierarchy of folders and files, each with metrics. `rloc` is a file's
real line count, which drives the tree-map area. `incoming` is how many tracked modules import it, which
drives the edge arrows in the dependency view.

The map is display only. The one complexity number anyone judges by is per function, and ruff owns it:
`max_complexity_per_function` is read from `ruff check --select C901`, so the map cannot disagree with
the gate. The file-level `complexity` and `logic_complexity` have no ruff aggregate, so they count the
gate's own nodes locally and rank files by heat. `--local-complexity` keeps the map's own per-function
walk as the alternative. The smell metrics (`long_method`, `long_parameter_list`,
`excessive_comments`), `comment_lines`, `number_of_functions` and `comment_ratio` are display too.

Import edges come from the same scan the type check uses.

Usage: `python -m scripts.review.lists.codecharta --write`, then load the reported path in the app.
"""

import argparse
import ast
import contextlib
import hashlib
import io
import json
import re
import subprocess
import tokenize
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import tracked_files

OUTPUT = project_cfg.STATE_DIR / "generated" / "shared" / "codecharta" / "cc.json"
SUFFIXES = frozenset({".py", ".md", ".bat"})
# - evidence, vendors and caches are not source anyone reviews, so they stay out of the map
SKIP_ROOTS = frozenset({"runs", "data", "frameworks", "trash", "state", "graphify-out", ".venv", ".git"})
# - the nodes ruff's McCabe rule counts, so the file total and the gate agree on what a decision is.
# - `elif` needs no node of its own: it is `If` inside `orelse`. ruff ignores `IfExp`, comprehensions,
# - `BoolOp`, `Assert` and `With`, so the map does too.
DECISIONS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.Match)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
TRIES = (ast.Try, ast.TryStar)
SCOPES = (*FUNCTIONS, ast.ClassDef, ast.Module)
# - the parser's own smell thresholds, so a file this marks smells the same way in the app
LONG_METHOD_RLOC = 10
LONG_PARAMETER_LIST = 4
EXCESSIVE_COMMENTS = 10
NODE_TYPES = {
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
    "sonar_code_smells": "absolute",
    "max_complexity_per_function": "absolute",
    "comment_ratio": "relative",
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
    "sonar_code_smells": {
        "title": "Code smells",
        "description": "Long methods, long parameter lists and excessive comments together",
    },
    "max_complexity_per_function": {
        "title": "Max complexity per function",
        "description": "The most paths through any one function body",
    },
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


def ruff_max_complexity() -> dict[Path, int]:
    """The gate's own peak per file, read from ruff so the map cannot drift from it.

    `max-complexity=0` makes ruff report every function, not just the ones over the limit. Exit 1 then
    means findings, not failure.
    """
    result = subprocess.run(
        [
            str(project_cfg.VENV_DIR / "Scripts" / "ruff.exe"),
            "check",
            "--select",
            "C901",
            "--config",
            "lint.mccabe.max-complexity=0",
            "--output-format",
            "json",
            ".",
        ],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(f"ruff C901 failed ({result.returncode}): {result.stderr.strip()[:300]}")
    peaks: dict[Path, int] = {}
    for item in json.loads(result.stdout or "[]"):
        match = re.search(r"\((\d+) >", str(item.get("message", "")))
        if not match:
            continue
        path = Path(str(item.get("filename", "")))
        key = (path if path.is_absolute() else project_cfg.BASE_DIR / path).resolve()
        peaks[key] = max(peaks.get(key, 0), int(match.group(1)))
    return peaks


def decisions_in(root: ast.AST) -> int:
    """The paths ruff's McCabe rule counts under one root.

    A `try` adds one only for its `else`: the handler is an `ExceptHandler` node, and `finally` adds
    nothing. A nested definition is counted by the caller, not here.
    """
    total = sum(1 for node in ast.walk(root) if isinstance(node, DECISIONS))
    total += sum(1 for node in ast.walk(root) if isinstance(node, TRIES) and node.orelse)
    return total


def local_max_complexity(tree: ast.Module) -> int:
    """The map's own peak per function, following the gate's node set.

    `--local-complexity` uses this instead of ruff. A nested definition counts into its parent, as ruff
    counts it, so the two report the same number for the same source.
    """
    peak = 0
    for node in _function_spans(tree):
        nested = sum(1 for child in ast.walk(node) if isinstance(child, FUNCTIONS) and child is not node)
        peak = max(peak, 1 + decisions_in(node) + nested)
    return peak


def _function_spans(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [node for node in ast.walk(tree) if isinstance(node, FUNCTIONS)]


def complexity_metrics(source: str, tree: ast.Module, max_function_complexity: int) -> dict[str, Any]:
    """The per-file metrics the map carries, with the per-function peak supplied by its owner.

    `complexity` counts every path through the file, a function definition included. `logic_complexity`
    is the same count with the definitions left out. The three smell metrics use CodeCharta's thresholds,
    so a file this marks smells the same way in the app. Nothing reads them as a judgment.
    """
    # - a definition is one more path into the file, so it lifts `complexity` and not `logic_complexity`
    decisions = decisions_in(tree)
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
    excessive = int(len(comments) > EXCESSIVE_COMMENTS)
    return {
        "loc": loc,
        "rloc": rloc,
        "complexity": decisions + definitions,
        "logic_complexity": decisions,
        "comment_lines": len(comments),
        "number_of_functions": functions,
        "long_method": long_method,
        "long_parameter_list": long_parameters,
        "excessive_comments": excessive,
        "comment_ratio": round(len(comments) / rloc, 2) if rloc else 0.0,
        # - the app's Code Smells scenario reads one count, so the three smells above are summed here
        "sonar_code_smells": long_method + long_parameters + excessive,
        "max_complexity_per_function": max_function_complexity,
    }


API_VERSION = "2.0"


def node_id(relative: str) -> str:
    """A stable id per path, which is how the 2.0 format keys every node's metrics."""
    return hashlib.sha256(relative.encode("utf-8")).hexdigest()[:16]


def build(*, local_complexity: bool = False) -> dict[str, Any]:
    """The tree, the metric lens, the incoming count per module, and the import edges.

    The app speaks `apiVersion 2.0`: `meta`, `files` with ids, and `lenses.metrics.attributes` keyed by
    that id. A 1.3 map loads its tree and drops every metric, so the version and the keying both matter.
    """
    peaks = {} if local_complexity else ruff_max_complexity()
    files = [
        path
        for path in tracked_files()
        if path.suffix in SUFFIXES
        and path.is_file()
        and path.relative_to(project_cfg.BASE_DIR).parts[0] not in SKIP_ROOTS
    ]
    by_module = {module_name(path): path for path in files if path.suffix == ".py"}
    identifiers = {path: node_id(path.relative_to(project_cfg.BASE_DIR).as_posix()) for path in files}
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
            edges.append(
                {
                    "fromId": identifiers[by_module[module_by_name]],
                    "toId": identifiers[by_module[target]],
                    "attributes": {"imports": 1},
                }
            )
    root: dict[str, Any] = {"id": node_id("root"), "name": "root", "type": "Folder", "children": []}
    attributes: dict[str, dict[str, Any]] = {}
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
                peak = local_max_complexity(tree) if local_complexity else peaks.get(path.resolve(), 0)
                metrics.update(complexity_metrics(source, tree, peak))
                metrics["incoming"] = incoming.get(module_name(path), 0)
        else:
            # - a document or a batch file no parser reads has only the line counts, so the tree map keeps it
            metrics["rloc"] = sum(1 for line in source.splitlines() if line.strip())
        identifier = identifiers[path]
        attributes[identifier] = metrics
        _attach(root, relative.parts, {"id": identifier, "name": path.name, "type": "File"})
    # - a folder's numbers are the sum of what it holds, which is what sizes a collapsed tree map
    _roll_up(root, attributes)
    return {
        "meta": {"projectName": project_cfg.BASE_DIR.name, "apiVersion": API_VERSION},
        "files": [root],
        "lenses": {
            "metrics": {"attributeTypes": NODE_TYPES, "attributeDescriptors": DESCRIPTORS, "attributes": attributes},
            "dependency": {
                "edges": edges,
                "attributeTypes": {"imports": "absolute"},
                "attributeDescriptors": {"imports": DESCRIPTORS["imports"]},
            },
        },
    }


def _attach(folder: dict[str, Any], parts: tuple[str, ...], node: dict[str, Any], prefix: str = "") -> None:
    """Add a file under its folder path, creating any folder that is not there yet.

    A folder id is its full path, so two folders with one name stay distinct and the id is stable.
    """
    if not parts:
        folder["children"].append(node)
        return
    head, rest = parts[0], parts[1:]
    path = f"{prefix}/{head}" if prefix else head
    children = folder["children"]
    child = next((c for c in children if c["name"] == head and c["type"] == "Folder"), None)
    if child is None:
        child = {"id": node_id(f"folder:{path}"), "name": head, "type": "Folder", "children": []}
        children.append(child)
    _attach(child, rest, node, path)


def _sum_into(total: dict[str, Any], values: dict[str, Any]) -> None:
    """Add one node's metrics into its folder's, so a collapsed folder keeps its readable size."""
    for name, value in values.items():
        if isinstance(value, int | float):
            total[name] = total.get(name, 0) + value


def _roll_up(folder: dict[str, Any], attributes: dict[str, dict[str, Any]]) -> None:
    """Every folder gets the sum of what it holds, because the app reads metrics per node, not per leaf."""
    total: dict[str, Any] = {}
    for child in folder.get("children") or []:
        if child["type"] == "Folder":
            _roll_up(child, attributes)
        held = attributes.get(child["id"]) or {}
        _sum_into(total, held)
    # - a folder's own entry is the sum, added after its children so nothing is counted twice
    attributes[folder["id"]] = total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write cc.json; without it, print the summary")
    parser.add_argument(
        "--local-complexity",
        action="store_true",
        help="count per-function complexity locally instead of reading ruff, so the map's own number shows",
    )
    args = parser.parse_args(argv)
    payload = build(local_complexity=args.local_complexity)
    files = sum(1 for node in _walk(payload["files"][0]) if node["type"] == "File")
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
