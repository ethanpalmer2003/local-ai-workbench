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
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from src.config import project_config as project_cfg
from src.config.models import model_languages
from src.config.shared import inference_engines
from src.review.registries.navigation import BAT_PAGE, CHECK_PAGE, TEST_PAGE, write_pages
from src.shared.platform import api as platform_api
from src.shared.platform.executables import which_executable


@dataclass(frozen=True)
class PageRefresh:
    """One generator a staged data source triggers, with the page it writes."""

    source: str
    module: str
    arguments: tuple[str, ...]
    page: Path


def _page_refreshes() -> tuple[PageRefresh, ...]:
    """Pages derived from tracked YAML/JSON data and the generators that refresh them."""
    sources = (
        (
            project_cfg.FUTURE_MODELS_PATH,
            "src.tools.reporting.model_memory",
            ("--write-future-page",),
            project_cfg.GENERATED_FUTURE_MODELS_PAGE,
        ),
        (
            model_languages.CATALOG_PATH,
            "src.tools.reporting.language_matrix",
            (),
            project_cfg.GENERATED_LANGUAGE_MATRIX_PAGE,
        ),
        (
            inference_engines.RECORDS_PATH,
            "src.tools.reporting.default_stack",
            (),
            project_cfg.GENERATED_DEFAULT_STACK_PAGE,
        ),
        (inference_engines.RECORDS_PATH, "src.tools.reporting.engine_roster", (), project_cfg.GENERATED_ENGINES_PAGE),
        (
            project_cfg.ENGINE_EVIDENCE_SNAPSHOT,
            "src.tools.reporting.engine_roster",
            (),
            project_cfg.GENERATED_ENGINES_PAGE,
        ),
    )
    return tuple(
        PageRefresh(project_cfg.repo_relative(source), module, arguments, page)
        for source, module, arguments, page in sources
    )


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


def _format_python(files: Sequence[str], execute: Callable[..., subprocess.CompletedProcess[str]]) -> int:
    """Run the deterministic Python fixers and return the first failing status."""
    if not files:
        return 0
    checks = (
        ["-m", "ruff", "check", "--fix", "--config", "pyproject.toml"],
        ["-m", "ruff", "format", "--config", "pyproject.toml"],
    )
    for args in checks:
        run = execute([sys.executable, *args, *files], check=False)
        if run.returncode:
            return run.returncode
    return 0


def _refresh_pages(
    refreshes: Sequence[PageRefresh], execute: Callable[..., subprocess.CompletedProcess[str]]
) -> tuple[int, set[str]]:
    """Run each triggered page generator once and return its status and page paths."""
    pages: set[str] = set()
    commands: set[tuple[str, ...]] = set()
    for refresh in refreshes:
        command = (sys.executable, "-m", refresh.module, *refresh.arguments)
        if command not in commands:
            commands.add(command)
            run = execute([*command], check=False)
            if run.returncode:
                return run.returncode, pages
        pages.add(str(refresh.page))
    return 0, pages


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
    data_files = read_staged((".yaml", ".yml", ".json"))
    refreshes = [refresh for refresh in _page_refreshes() if refresh.source in data_files]
    if not text_files and not js_files and not refreshes:
        return 0
    status = _format_python(python_files, execute)
    if status:
        return status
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
    generated_pages = {str(page) for page in (BAT_PAGE, TEST_PAGE, CHECK_PAGE)} if text_files else set()
    status, refreshed_pages = _refresh_pages(refreshes, execute)
    if status:
        return status
    generated_pages.update(refreshed_pages)
    restaged = sorted({*python_files, *text_files, *js_files, *generated_pages})
    execute(["git", "add", "--", *restaged], check=True)
    print(f"[INFO] formatter restaged {len(restaged)} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
