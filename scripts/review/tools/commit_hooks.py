"""Run grouped commit hook checks, printing individual output only when one fails."""

import argparse
import contextlib
import io
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.review.checks.prose import commit_message, typography
from scripts.review.tools import commit_privacy, ensure_hooks, format_staged
from scripts.shared import file_sets

HARNESS_TESTS = ("harness/policies/policies.test.js", "harness/policies/adapters.test.js")
EXCLUDED_PREFIXES = ("data/", "frameworks/", "trash/", "state/", "runs/tests/", "runs/benchmarks/")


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


def _run_group(label: str, checks: Sequence[Check]) -> int:
    """Run checks in order, printing one success line or the first failure's output."""
    for check in checks:
        status, output = _captured(check.run)
        if status:
            print(f"[FAIL] {label}: {check.name}")
            if output:
                print(output, end="" if output.endswith("\n") else "\n")
            return status
    names = ", ".join(check.name for check in checks)
    print(f"[OK] {label}: {names}")
    return 0


def _harness_tests() -> int:
    """Run the Node policy tests, showing test detail only when they fail."""
    result = subprocess.run(
        ["node", "--test", *HARNESS_TESTS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        if result.stdout:
            print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
        if result.stderr:
            print(result.stderr, end="" if result.stderr.endswith("\n") else "\n")
    return result.returncode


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


def _fast_checks() -> tuple[Check, ...]:
    return (
        Check("ensure hooks", lambda: ensure_hooks.main([])),
        Check("format staged", format_staged.main),
        Check("ASCII punctuation", _punctuation),
        Check("harness policy tests", _harness_tests),
    )


def _message_checks(message_file: str | None) -> tuple[Check, ...]:
    return (
        Check("commit privacy", lambda: commit_privacy.main([message_file] if message_file else [])),
        Check("commit prose", lambda: commit_message.main([message_file] if message_file else [])),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("fast", "message", "harness"))
    parser.add_argument("message_file", nargs="?")
    args = parser.parse_args(argv)
    if args.mode == "fast":
        return _run_group("fast commit checks", _fast_checks())
    if args.mode == "message":
        return _run_group("commit message checks", _message_checks(args.message_file))
    return _run_group("harness policy tests", (Check("harness policy tests", _harness_tests),))


if __name__ == "__main__":
    raise SystemExit(main())
