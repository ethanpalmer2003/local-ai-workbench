"""Fix and format the staged files, regenerate pages, then re-stage them.

Pre-commit aborts when a fixer rewrites a file, forcing a re-stage of content the same hook run
already validated. This runner applies every deterministic fix available: lint fixes, Python and
JavaScript formatting, dictionary spelling, semicolon splits and regenerated navigation pages. It works on exactly the
staged set, re-stages
the same paths, and exits clean so the commit records what was tested. Anything left needs judgment
and still fails: unfixable lint, unknown spellings and findings no fixer covers.
"""

import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from src.config import project_config as project_cfg
from src.review.registries.navigation import BAT_PAGE, CHECK_PAGE, TEST_PAGE, write_pages
from src.shared.platform import api as platform_api
from src.shared.platform.executables import which_executable


@dataclass(frozen=True)
class FormatStagedSeams:
    """Optional staged-file, tool and page collaborators for one format pass."""

    staged: Callable[[tuple[str, ...]], list[str]] | None = None
    codespell: Callable[[], str] | None = None
    bun: Callable[[], str] | None = None
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None
    writer: Callable[[], object] | None = None


def _staged(suffixes: tuple[str, ...]) -> list[str]:
    """Staged paths with one of the suffixes that still exist, in git's order."""
    names = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [name for name in names if name.endswith(suffixes) and Path(name).is_file()]


def _bun() -> str:
    """The Bun executable for JavaScript formatting."""
    return project_cfg.bun_executable()


def _codespell() -> str:
    """The codespell executable beside this interpreter, or on PATH under uv run."""
    found = which_executable("codespell")
    if found:
        return found
    return str(Path(sys.executable).with_name("codespell" + platform_api.EXECUTABLE_SUFFIX))


def main(*, seams: FormatStagedSeams | None = None) -> int:
    active = FormatStagedSeams() if seams is None else seams
    read_staged = _staged if active.staged is None else active.staged
    find_codespell = _codespell if active.codespell is None else active.codespell
    find_bun = _bun if active.bun is None else active.bun
    execute = subprocess.run if active.runner is None else active.runner
    write = write_pages if active.writer is None else active.writer
    python_files = read_staged((".py", ".pyi"))
    text_files = read_staged((".py", ".pyi", ".md"))
    js_files = read_staged((".js", ".mjs", ".cjs", ".ts", ".tsx"))
    if not text_files and not js_files:
        return 0
    if python_files:
        checks = (
            ["-m", "ruff", "check", "--fix", "--config", "pyproject.toml"],
            ["-m", "ruff", "format", "--config", "pyproject.toml"],
        )
        for args in checks:
            run = execute([sys.executable, *args, *python_files], check=False)
            if run.returncode:
                return run.returncode
    if text_files:
        spelled = execute(
            [find_codespell(), "--write-changes", "--ignore-words=.codespell-ignore.txt", *text_files], check=False
        )
        if spelled.returncode:
            return spelled.returncode
        fixed = execute([sys.executable, "-m", "src.review.checks.style.semicolons", "--fix", *text_files], check=False)
        if fixed.returncode:
            return fixed.returncode
        write()
    if js_files:
        formatted = execute([find_bun(), "fmt", *js_files], check=False)
        if formatted.returncode:
            return formatted.returncode
    pages = [str(page) for page in (BAT_PAGE, TEST_PAGE, CHECK_PAGE)] if text_files else []
    restaged = sorted({*python_files, *text_files, *js_files, *pages})
    execute(["git", "add", "--", *restaged], check=True)
    print(f"[INFO] formatter restaged {len(restaged)} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
