"""Format and lint-fix the staged Python files, then re-stage them.

Pre-commit's default behavior aborts the commit when a fixer rewrites a file, which only
forces a re-stage of content the gate and suite in the same hook run already validated. This
runner fixes and formats exactly the staged set, re-stages the same paths, and exits clean,
so the commit records what was tested. Unfixable lint still fails the commit.
"""

import subprocess
import sys
from pathlib import Path


def staged_python() -> list[str]:
    """Staged .py/.pyi paths that still exist, in git's order."""
    names = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [name for name in names if name.endswith((".py", ".pyi")) and Path(name).is_file()]


def main() -> int:
    files = staged_python()
    if not files:
        return 0
    checks = (
        ["-m", "ruff", "check", "--fix", "--config", "pyproject.toml"],
        ["-m", "ruff", "format", "--config", "pyproject.toml"],
    )
    for args in checks:
        run = subprocess.run([sys.executable, *args, *files], check=False)
        if run.returncode:
            return run.returncode
    subprocess.run(["git", "add", "--", *files], check=True)
    print(f"[INFO] formatter restaged {len(files)} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
