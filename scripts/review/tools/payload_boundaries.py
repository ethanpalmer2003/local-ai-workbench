"""Report raw JSON parsing and loose dict payload annotations in production sources.

External data becomes a named parser result at the boundary. This report counts raw `json` calls,
browser `.json()` reads and `dict[str, object]` / `dict[str, Any]` annotations so a new boundary can
be routed through one typed parser instead of spreading another loose shape. It only reports.
"""

import ast
import re

from scripts.shared.cli import report_scan
from scripts.shared.file_sets import maintained_files
from scripts.shared.io.paths import display_path

ROOTS = ("scripts/config/", "scripts/launchers/", "scripts/review/", "scripts/shared/", "scripts/tools/")
BROWSER_SUFFIXES = frozenset({".js", ".cjs", ".mjs"})
PYTHON_JSON_CALLS = frozenset({"loads", "load"})
LOOSE_DICT = re.compile(r"\bdict\[str,\s*(?:Any|object)\]")
BROWSER_JSON = re.compile(r"\.json\(\)")


def _python_counts(text: str) -> dict[str, int]:
    """Raw JSON calls and loose dict annotations in one Python source."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    calls = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        if (func.attr in PYTHON_JSON_CALLS and isinstance(func.value, ast.Name)) or (
            func.attr == "json" and not node.args
        ):
            calls += 1
    return {"json": calls, "dict": len(LOOSE_DICT.findall(text))}


def _browser_counts(text: str) -> dict[str, int]:
    return {"json": len(BROWSER_JSON.findall(text)), "dict": 0}


def _scan() -> list[str]:
    """One summary row for every production source with a raw parse or loose dict annotation."""
    found = []
    for path in maintained_files():
        relative = display_path(path)
        if not relative.startswith(ROOTS):
            continue
        if path.suffix == ".py":
            counts = _python_counts(path.read_text(encoding="utf-8-sig", errors="replace"))
        elif path.suffix in BROWSER_SUFFIXES:
            counts = _browser_counts(path.read_text(encoding="utf-8-sig", errors="replace"))
        else:
            continue
        total = sum(counts.values())
        if total:
            found.append(f"{relative}: json={counts['json']} loose-dict={counts['dict']}")
    return found


def main() -> int:
    return report_scan(__doc__, _scan)


if __name__ == "__main__":
    raise SystemExit(main())
