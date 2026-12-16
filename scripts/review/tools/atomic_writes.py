"""Report direct write calls that bypass the shared atomic writer.

Persisted state and configuration should converge through a same-folder temporary file and replace.
This report lists direct `write_text`/`write_bytes` calls outside a temporary-file variable so a
reader can route persistence through `scripts.shared.io.atomic`. It only reports.
"""

import ast
from pathlib import Path

from scripts.shared.cli import report_scan
from scripts.shared.file_sets import maintained_files
from scripts.shared.io.paths import display_path

ROOTS = ("scripts/config/", "scripts/launchers/", "scripts/review/", "scripts/shared/", "scripts/tools/")
WRITE_METHODS = frozenset({"write_text", "write_bytes"})


def _direct_writes(path: Path) -> list[str]:
    """Every direct write call in one Python file outside a temporary variable name."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in WRITE_METHODS:
            continue
        owner = ast.unparse(node.func.value)
        if any(word in owner.casefold() for word in ("temp", "tmp")):
            continue
        found.append(f"{display_path(path)}:{node.lineno}: {owner}.{node.func.attr}")
    return sorted(found, key=lambda item: int(item.rsplit(":", 2)[1]))


def _scan() -> list[str]:
    """Every direct non-temporary write across maintained production Python modules."""
    found = []
    for path in maintained_files():
        relative = display_path(path)
        if path.suffix != ".py" or relative.startswith("scripts/tests/"):
            continue
        if relative.startswith(ROOTS):
            found.extend(_direct_writes(path))
    return found


def main() -> int:
    return report_scan(__doc__, _scan)


if __name__ == "__main__":
    raise SystemExit(main())
