"""Package markers carry no code: an `__init__.py` is a docstring and nothing else.

Code in an init runs on every submodule import and hides where a value lives, so a constant or a re-export
placed there is invisible to a reader of the package folder. Names belong in a named module beside the
marker. The import graph still adds parent-package edges from the marker file itself, so emptying an init
changes no edge.
"""

import argparse
import ast
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.reuse import MAX_REPORTED
from scripts.review.section_output import emit_findings
from scripts.shared.import_graph import ast_parse_text_or_file
from scripts.shared.paths import display_path


def issues(path: Path) -> list[str]:
    """Every statement an `__init__.py` carries past its module docstring."""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="ignore")
    except OSError:
        return [f"{display_path(path)}: cannot parse"]
    # an empty marker is clean. The shared parser answers None for empty text, so it never sees one
    if not text.strip():
        return []
    tree = ast_parse_text_or_file(text)
    if tree is None:
        return [f"{display_path(path)}: cannot parse"]
    body = tree.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    return [
        f"{display_path(path)}:{node.lineno}: package marker carries code; move it to a named module" for node in body
    ]


def targets(paths: list[str]) -> list[Path]:
    """The `__init__.py` files under the given paths, or every one under `scripts/`."""
    found: list[Path] = []
    for raw in paths or [str(project_cfg.SCRIPTS_DIR)]:
        path = Path(raw)
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            found.extend(candidate for candidate in path.rglob("__init__.py") if "__pycache__" not in candidate.parts)
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, prog="package_markers")
    parser.add_argument("roots", nargs="*", help="scan roots (default: every package under scripts/)")
    args = parser.parse_args(argv)
    files = targets(args.roots)
    found: list[str] = []
    for path in files:
        found.extend(issues(path))
    emit_findings(found[:MAX_REPORTED])
    if found:
        print(f"[FAIL] Package markers: {len(found)} statement(s) past the docstring in {len(files)} file(s)")
        return 1
    print(f"[OK] Package markers: {len(files)} file(s), docstring only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
