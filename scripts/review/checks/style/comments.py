"""Comment policy: Python has no comments except a first-line shebang.

Rationale belongs in a module, class or function docstring, or in a name. A detached comment drifts
away from the code it describes and is never checked by the compiler or tests.
"""

import io
import tokenize
from pathlib import Path

from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.core.sources import check_targets
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_findings


def _issues(path: Path) -> list[str]:
    """Policy breaches in one file, as printable lines."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    found = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for token in tokens:
            if token.type != tokenize.COMMENT:
                continue
            if token.start == (1, 0) and token.string.startswith("#!"):
                continue
            body = token.string.lstrip("#").strip()
            found.append(f"{display_path(path)}:{token.start[0]}: comment ({body[:40]})")
    except (tokenize.TokenError, IndentationError):
        return found
    return found


def main(argv: list[str] | None = None) -> int:
    files = check_targets(argv, (".py",))
    found = [issue for path in files for issue in _issues(path)]
    if not found:
        print(f"[OK] Comments: {len(files)} files, 0 issues")
        return 0
    emit_findings(found[:MAX_REPORTED])
    print(f"[FAIL] Comments: {len(found)} issue(s) in {len(files)} files")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
