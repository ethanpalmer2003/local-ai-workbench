"""Code review counts for the workbench Review tab: files, classes, functions by type and section."""

import ast
import time
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.config import project_config as project_cfg
from src.review.audit import inventory_code


@lru_cache(maxsize=4096)
def _cached_python_counts(path_text: str, mtime_ns: int, size: int) -> tuple[int, int]:
    """Classes and functions for one unchanged Python file."""
    try:
        tree = ast.parse(Path(path_text).read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return 0, 0
    classes = sum(isinstance(node, ast.ClassDef) for node in ast.walk(tree))
    functions = sum(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) for node in ast.walk(tree))
    return classes, functions


def _python_counts(path: Path) -> tuple[int, int]:
    """Classes and functions in one Python source file, or zeroes when it cannot be parsed."""
    try:
        stat = path.stat()
    except OSError:
        return 0, 0
    return _cached_python_counts(str(path), stat.st_mtime_ns, stat.st_size)


def _section(path: str) -> str:
    """Top-level folder, or the first two segments under src so the big source area stays readable."""
    parts = Path(path).parts
    if len(parts) > 2 and parts[0] == "src":
        return "/".join(parts[:2])
    return parts[0] if len(parts) > 1 else "root"


def _area(directory: str) -> str:
    return "root" if directory == "." else directory.split("/", 1)[0]


_cache: tuple[float, Path, dict[str, Any]] | None = None


def rows(*, root: Path | None = None) -> dict[str, Any]:
    """Source-file and maintained-file counts from the shared code inventory."""
    global _cache
    base = project_cfg.BASE_DIR if root is None else root
    if root is None and _cache is not None and _cache[1] == base and time.monotonic() - _cache[0] < 60:
        return deepcopy(_cache[2])
    payload = _build_rows(base)
    if root is None:
        _cache = (time.monotonic(), base, payload)
    return payload


def _build_rows(base: Path) -> dict[str, Any]:
    folders, source_files = inventory_code.repository_inventory(base)
    types: dict[str, dict[str, Any]] = {}
    sections: dict[str, dict[str, Any]] = {}
    areas: dict[str, dict[str, Any]] = {}
    for folder in folders:
        name = _area(str(folder["directory"]))
        bucket = areas.setdefault(name, {"files": 0, "folders": 0, "markdown_files": 0, "python_modules": 0})
        bucket["files"] += int(folder["files"])
        bucket["folders"] += 1
        bucket["markdown_files"] += int(folder["markdown_files"])
        bucket["python_modules"] += int(folder["python_modules"])
    totals = {
        "files": 0,
        "all_files": sum(int(folder["files"]) for folder in folders),
        "lines": 0,
        "classes": 0,
        "functions": 0,
    }
    for item in source_files:
        relative = str(item["path"])
        kind = str(item["type"])
        lines = int(item["lines"])
        classes, functions = _python_counts(base / relative) if kind == "py" else (0, 0)
        totals["files"] += 1
        totals["lines"] += lines
        totals["classes"] += classes
        totals["functions"] += functions
        for table, key in ((types, kind), (sections, _section(relative))):
            bucket = table.setdefault(key, {"files": 0, "lines": 0, "classes": 0, "functions": 0})
            bucket["files"] += 1
            bucket["lines"] += lines
            bucket["classes"] += classes
            bucket["functions"] += functions

    def _table(column: str, values: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {column: name, **counts}
            for name, counts in sorted(values.items(), key=lambda pair: (-pair[1]["files"], pair[0]))
        ]

    return {
        "totals": totals,
        "by_type": _table("type", types),
        "by_section": _table("section", sections),
        "by_area": _table("area", areas),
    }
