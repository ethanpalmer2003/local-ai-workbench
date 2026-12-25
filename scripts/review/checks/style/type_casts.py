"""Type casts: a maintained module may not silence the type checker with `typing.cast`.

Narrow with `isinstance`, a callable check or a validated boundary object instead. Inline
`# type: ignore` and `# pyright: ignore` are already rejected by `comments.py`. The tests tree is
exempt because fixtures double arbitrary objects.
"""

import ast
from pathlib import Path

from scripts.review.checks import source_findings
from scripts.shared.io.paths import display_path


def _typing_names(tree: ast.AST) -> tuple[set[str], set[str]]:
    """The local names bound to `typing.cast` and to the `typing` module."""
    casts: set[str] = set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "typing":
            for alias in node.names:
                if alias.name == "cast":
                    casts.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "typing":
                    modules.add(alias.asname or alias.name)
    return casts, modules


def _type_casts(path: Path) -> list[tuple[str, int, str]]:
    """(path, line, source text) for every `typing.cast` call in one module."""
    found = []
    relative = display_path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return found
    casts, modules = _typing_names(tree)
    lines = text.splitlines()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        imported = isinstance(func, ast.Name) and func.id in casts
        qualified = (
            isinstance(func, ast.Attribute)
            and func.attr == "cast"
            and isinstance(func.value, ast.Name)
            and func.value.id in modules
        )
        if imported or qualified:
            source = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ""
            found.append((relative, node.lineno, source[:120]))
    return found


def _findings(paths: list[Path] | None = None, *, root: Path | None = None) -> list[tuple[str, int, str]]:
    """Every `typing.cast` call outside the tests tree."""
    return source_findings.scan(_type_casts, paths, root=root)


def main(argv: list[str] | None = None) -> int:
    return source_findings.report(
        argv, __doc__ or "", "call", "Type casts", "cast(s) outside the tests tree", _findings
    )


if __name__ == "__main__":
    raise SystemExit(main())
