"""Fix and format the staged files, regenerate pages, then re-stage them.

Pre-commit's default behavior aborts the commit when a fixer rewrites a file, which only
forces a re-stage of content the gate and suite in the same hook run already validated. This
runner applies every deterministic fix there is today (lint fixes, formatting, dictionary
spelling, regenerated navigation pages) to exactly the staged set, re-stages the same paths,
and exits clean, so the commit records what was tested. Anything left needs judgment and
still fails the commit: unfixable lint, unknown spellings, and every finding no fixer owns.
"""

import shutil
import subprocess
import sys
from pathlib import Path

from scripts.review.registries.navigation import BAT_PAGE, CHECK_PAGE, TEST_PAGE, write_pages
from scripts.shared.platform import api as platform_api


def _staged(suffixes: tuple[str, ...]) -> list[str]:
    """Staged paths with one of the suffixes that still exist, in git's order."""
    names = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [name for name in names if name.endswith(suffixes) and Path(name).is_file()]


def _codespell() -> str:
    """The codespell executable beside this interpreter, or on PATH under uv run."""
    found = shutil.which("codespell")
    if found:
        return found
    return str(Path(sys.executable).with_name("codespell" + platform_api.EXECUTABLE_SUFFIX))


def main() -> int:
    python_files = _staged((".py", ".pyi"))
    text_files = _staged((".py", ".pyi", ".md"))
    if not text_files:
        return 0
    if python_files:
        checks = (
            ["-m", "ruff", "check", "--fix", "--config", "pyproject.toml"],
            ["-m", "ruff", "format", "--config", "pyproject.toml"],
        )
        for args in checks:
            run = subprocess.run([sys.executable, *args, *python_files], check=False)
            if run.returncode:
                return run.returncode
    spelled = subprocess.run(
        [_codespell(), "--write-changes", "--ignore-words=.codespell-ignore.txt", *text_files], check=False
    )
    if spelled.returncode:
        return spelled.returncode
    write_pages()
    pages = [str(page) for page in (BAT_PAGE, TEST_PAGE, CHECK_PAGE)]
    restaged = sorted({*python_files, *text_files, *pages})
    subprocess.run(["git", "add", "--", *restaged], check=True)
    print(f"[INFO] formatter restaged {len(restaged)} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
