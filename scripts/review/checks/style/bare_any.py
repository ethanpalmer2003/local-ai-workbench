"""A maintained signature may not be a bare `Any`: name the real type, or `object` when opaque.

`dict[str, Any]` is the accepted JSON idiom and is not flagged. A parameter or return annotated
exactly `Any` switches type checking off at a boundary and lets the value flow onward unchecked. The
tests tree is the only exemption, because its fixtures double for arbitrary values.
"""

import ast
from pathlib import Path

from scripts.review.checks import source_findings
from scripts.shared.io.paths import display_path


def _bare_any(path: Path) -> list[tuple[str, int, str]]:
    """(path, line, signature text) for every parameter or return annotated exactly `Any`."""
    found = []
    relative = display_path(path)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return found
    for function in [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]:
        arguments = [
            *function.args.posonlyargs,
            *function.args.args,
            *function.args.kwonlyargs,
            *([function.args.vararg] if function.args.vararg else []),
            *([function.args.kwarg] if function.args.kwarg else []),
        ]
        for argument in arguments:
            if isinstance(argument.annotation, ast.Name) and argument.annotation.id == "Any":
                found.append((relative, function.lineno, f"{function.name}({argument.arg}: Any)"))
        if isinstance(function.returns, ast.Name) and function.returns.id == "Any":
            found.append((relative, function.lineno, f"{function.name}() -> Any"))
    return found


def findings(paths: list[Path] | None = None, *, root: Path | None = None) -> list[tuple[str, int, str]]:
    """Every bare `Any` outside the tests tree."""
    return source_findings.scan(_bare_any, paths, root=root)


def main(argv: list[str] | None = None) -> int:
    return source_findings.report(
        argv, __doc__ or "", "signature", "Bare Any", "signature(s) outside the tests tree", findings
    )


if __name__ == "__main__":
    raise SystemExit(main())
