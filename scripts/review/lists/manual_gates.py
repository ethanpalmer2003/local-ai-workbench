"""Live inventory of the full-run guard: every call site, computed from source.

A written list of these call sites would rot on the first refactor, so nothing else names them;
ask this module instead. Kinds are guard (calls consent.full_run_refused), definition (consent.py
itself), and test.
"""

import ast
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import maintained_files
from scripts.shared.tables import render_table

GUARD_CALL = "full_run_refused"
CONSENT_MODULE = "scripts/shared/consent.py"
# - the runner, registry and validate live under scripts/tests/ too, so only cases/ counts as tests
TEST_CASES_DIR = "scripts/tests/cases/"


@dataclass(frozen=True)
class Usage:
    file: str
    line: int
    kind: str


def _calls_guard(node: ast.Call) -> bool:
    """Whether this call invokes consent.manual_refused, directly or through the module."""
    func = node.func
    return (isinstance(func, ast.Name) and func.id == GUARD_CALL) or (
        isinstance(func, ast.Attribute) and func.attr == GUARD_CALL
    )


def _python_usages(path: Path, relative: str) -> list[Usage]:
    """Guard calls in one Python file, with their line numbers."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return []
    found: list[Usage] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _calls_guard(node):
            found.append(Usage(relative, node.lineno, "test" if relative.startswith(TEST_CASES_DIR) else "guard"))
        elif relative == CONSENT_MODULE and isinstance(node, ast.FunctionDef) and node.name == GUARD_CALL:
            found.append(Usage(relative, node.lineno, "definition"))
    return found


def usages(paths: list[Path] | None = None) -> list[Usage]:
    """Every live guard call and its definition, sorted by file and line."""
    files = [path for path in maintained_files() if path.suffix == ".py"] if paths is None else paths
    found: list[Usage] = []
    for path in files:
        if path.suffix != ".py":
            continue
        try:
            relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        except ValueError:
            continue
        found.extend(_python_usages(path, relative))
    return sorted(found, key=lambda use: (use.file, use.line))


def report() -> str:
    """The inventory as an aligned table, for the console or an answer."""
    return render_table([[use.file, str(use.line), use.kind] for use in usages()], ["file", "line", "kind"])


def main() -> int:
    print(report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
