"""Run grouped commit hook checks, printing individual output only when one fails."""

import argparse
import contextlib
import io
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.audit import inventory_code
from scripts.review.checks.prose import commit_message, typography
from scripts.review.checks.style import line_length
from scripts.review.tools import commit_privacy, ensure_hooks, format_staged, hook_timing
from scripts.shared import file_sets
from scripts.shared.cli import safe_console
from scripts.shared.io.paths import display_path
from scripts.shared.tables import render_table
from scripts.tools.maintenance import sync_repo

HARNESS_TESTS = (
    "harness/policies/policies.test.js",
    "harness/policies/adapters.test.js",
    "harness/guards/imports.test.js",
)
EXCLUDED_PREFIXES = (
    "data/",
    "frameworks/",
    "trash/",
    "state/",
    display_path(project_cfg.TEST_OUTPUT_DIR) + "/",
    display_path(project_cfg.BENCHMARK_OUTPUT_DIR) + "/",
)


@dataclass(frozen=True)
class Check:
    """One named check in a grouped hook run."""

    name: str
    run: Callable[[], int]


def _captured(action: Callable[[], int]) -> tuple[int, str]:
    """Run one check and return its status with everything it printed."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
        status = action()
    return status, buffer.getvalue()


def _run_group(
    label: str, checks: Sequence[Check], *, stage: str | None = None, fresh: bool = False, finish: bool = False
) -> int:
    """Run checks in order, printing one success line or the first failure's output, and time each one."""
    if stage:
        hook_timing.begin(stage, fresh=fresh)
    prefixes = {"fast commit checks": "fast", "commit message checks": "message", "pre-push checks": "push"}
    prefix = prefixes.get(label, label)
    for check in checks:
        started = time.perf_counter()
        status, output = _captured(check.run)
        if stage:
            hook_timing.add(stage, f"{prefix}: {check.name}", time.perf_counter() - started)
        if status:
            print(f"[FAIL] {label}: {check.name}")
            if output:
                print(output, end="" if output.endswith("\n") else "\n")
            if stage and finish:
                hook_timing.finish(stage)
            return status
    names = ", ".join(check.name for check in checks)
    print(f"[OK] {label}: {names}")
    if stage and finish:
        hook_timing.finish(stage)
    return 0


def _report_failure(result: subprocess.CompletedProcess[str]) -> None:
    """Print a failed command's captured output, and nothing for a passing command."""
    if not result.returncode:
        return
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, end="" if result.stderr.endswith("\n") else "\n")


def _captured_command(command: Sequence[str], cwd: Path | None = None) -> int:
    """Run a command, printing its output only when it fails."""
    result = subprocess.run(
        list(command),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        cwd=None if cwd is None else str(cwd),
    )
    _report_failure(result)
    return result.returncode


def _harness_tests() -> int:
    """Run the Bun policy tests from harness/, avoiding Bun's slow root test scan."""
    folder = project_cfg.BASE_DIR / "harness"
    names = [Path(item).relative_to("harness").as_posix() for item in HARNESS_TESTS]
    return _captured_command((project_cfg.bun_executable(), "test", *names), cwd=folder)


def _push_checks() -> int:
    """Run the unscoped review gate and suite behind the push hook."""
    return _captured_command((sys.executable, "-m", "scripts.review", "--push", "--with-suite"))


def _selected_text_files(paths: Sequence[str]) -> list[str]:
    """Text files the punctuation check reads from a staged path list."""
    return [
        path
        for path in paths
        if file_sets.is_text(path) and not path.startswith(EXCLUDED_PREFIXES) and Path(path).is_file()
    ]


def _staged_text_files() -> list[str]:
    """Staged text files the punctuation check reads."""
    return _selected_text_files(file_sets.staged_since_head())


def _punctuation() -> int:
    paths = _staged_text_files()
    return typography.main(paths) if paths else 0


def _line_limits() -> int:
    paths = [project_cfg.BASE_DIR / path for path in file_sets.staged_since_head()]
    issues = inventory_code.line_limit_issues(paths)
    if not issues:
        return 0
    print(render_table([[issue] for issue in issues], ("issue",)))
    return 1


def _line_length() -> int:
    paths = [
        path
        for path in file_sets.staged_since_head()
        if path.endswith(".py") and (project_cfg.BASE_DIR / path).is_file()
    ]
    return line_length.main(paths) if paths else 0


def _fast_checks() -> tuple[Check, ...]:
    return (
        Check("ensure hooks", lambda: ensure_hooks.main([])),
        Check("format staged", format_staged.main),
        Check("line limits", _line_limits),
        Check("line length", _line_length),
        Check("ASCII punctuation", _punctuation),
        Check("harness policy tests", _harness_tests),
    )


def _message_checks(message_file: str | None) -> tuple[Check, ...]:
    return (
        Check("commit privacy", lambda: commit_privacy.main([message_file] if message_file else [])),
        Check("commit prose", lambda: commit_message.main([message_file] if message_file else [])),
    )


def _pre_push_checks() -> tuple[Check, ...]:
    return (
        Check("upstream sync", sync_repo.prepush),
        Check("harness policy tests", _harness_tests),
        Check("review gate and suite", _push_checks),
    )


def main(argv: list[str] | None = None) -> int:
    safe_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("fast", "message", "pre-push"))
    parser.add_argument("message_file", nargs="?")
    args = parser.parse_args(argv)
    if args.mode == "fast":
        return _run_group("fast commit checks", _fast_checks(), stage="commit", fresh=True)
    if args.mode == "message":
        return _run_group("commit message checks", _message_checks(args.message_file), stage="commit")
    return _run_group("pre-push checks", _pre_push_checks(), stage="push", fresh=True, finish=True)


if __name__ == "__main__":
    raise SystemExit(main())
