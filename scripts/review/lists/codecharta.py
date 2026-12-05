"""Write a CodeCharta `cc.json` of this repository's source tree, for the dependency and tree views.

CodeCharta reads one JSON file: a hierarchy of folders and files, each with metrics. Two metrics are
enough to be useful. `rloc` is a file's line count, which drives the tree-map area. `incoming` is how
many tracked modules import it, which drives the edge arrows in the dependency view, so a hub reads at
a glance. Import edges come from the same scan the type check uses.

Usage: `python -m scripts.review.lists.codecharta --write`, then load the reported path in the app.
"""

import argparse
import ast
import json
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import tracked_files

OUTPUT = project_cfg.STATE_DIR / "generated" / "shared" / "codecharta" / "cc.json"
SUFFIXES = frozenset({".py", ".md", ".bat"})
# - evidence, vendors and caches are not source anyone reviews, so they stay out of the map
SKIP_ROOTS = frozenset({"runs", "data", "frameworks", "trash", "state", "graphify-out", ".venv", ".git"})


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
        metrics: dict[str, int] = {"rloc": len(path.read_text(encoding="utf-8", errors="replace").splitlines())}
        if path.suffix == ".py":
            metrics["incoming"] = incoming.get(module_name(path), 0)
        _attach(root, relative.parts, {"name": path.name, "type": "File", "metrics": metrics})
    return {
        "projectName": project_cfg.BASE_DIR.name,
        "apiVersion": "1.3",
        "nodes": [root],
        "edges": edges,
        "attributeTypes": {"nodes": {"rloc": "absolute", "incoming": "absolute"}, "edges": {"imports": "absolute"}},
        "attributeDescriptors": {
            "rloc": {"title": "Lines", "description": "File length in lines"},
            "incoming": {"title": "Importers", "description": "Tracked modules that import this one"},
            "imports": {"title": "Imports", "description": "One tracked module importing another"},
        },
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
