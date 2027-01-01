"""JavaScript/TypeScript check: Bun type check, Bun lint and deterministic TypeScript rules.

`tsconfig.json` selects the maintained JavaScript and TypeScript modules checked through JSDoc.
Bun lint covers all tracked JavaScript and TypeScript. The source rules reject type assertions,
explicit `any`, and `console.log` in maintained TypeScript files.
"""

import re
import subprocess
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.core.config import REVIEW
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.file_sets import maintained_files
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_capped

TSC_LINE = re.compile(r"^(.+?)\((\d+),(\d+)\): (?:error|warning) (TS\d+): (.*)$")
ASSERTION = re.compile(r"\bas\s+(?:[A-Z][A-Za-z0-9_$.]*(?:<[^>]+>)?|string|number|boolean|unknown|any|const)\b")
ANY_ANNOTATION = re.compile(r":\s*any\b")
CONSOLE_LOG = re.compile(r"\bconsole\.log\s*\(")
FORMAT_SUFFIXES = frozenset({".js", ".cjs", ".mjs", ".ts", ".tsx"})


def _normalize_tsc(output: str) -> list[str]:
    """Turn tsc diagnostic lines into `path:line: message` findings."""
    issues: list[str] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        match = TSC_LINE.match(line)
        if match:
            path, line_no, _column, code, message = match.groups()
            issues.append(f"{path}:{line_no}: {code} {message}")
        else:
            issues.append(line)
    return issues


def _practice_issues(path: Path) -> list[str]:
    """None of the deterministic TypeScript style rules may fire in one module."""
    relative = display_path(path)
    found: list[str] = []
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        if ASSERTION.search(line):
            found.append(f"{relative}:{number}: type assertion")
        if ANY_ANNOTATION.search(line):
            found.append(f"{relative}:{number}: explicit any")
        if CONSOLE_LOG.search(line):
            found.append(f"{relative}:{number}: console.log")
    return found


def bun_format_check(paths: list[str] | None = None) -> int:
    """Check maintained JavaScript and TypeScript formatting with Bun."""
    if paths is None:
        files = [display_path(path) for path in maintained_files() if path.suffix in FORMAT_SUFFIXES]
    else:
        files = [path for path in paths if Path(path).suffix in FORMAT_SUFFIXES and (REVIEW.root / path).is_file()]
    if not files:
        return 0
    status, output = _run_bun(["fmt", "--check", *files])
    if status:
        print(output, end="" if output.endswith("\n") else "\n")
    return status


def _style_findings() -> list[str]:
    """Deterministic TypeScript practice findings outside the tests tree."""
    files = [
        path
        for path in maintained_files()
        if path.suffix in {".ts", ".tsx"} and not display_path(path).startswith(REVIEW.test_prefix)
    ]
    return [finding for path in files for finding in _practice_issues(path)]


def _run_bun(arguments: list[str]) -> tuple[int, str]:
    """Run one Bun command in the workspace and return its status and combined output."""
    bun = project_cfg.bun_executable()
    try:
        result = subprocess.run(
            [bun, *arguments],
            cwd=REVIEW.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=120,
        )
    except OSError:
        return 1, f"{bun}: JavaScript runtime missing"
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def _tsc_findings() -> tuple[int, list[str]]:
    """Run Bun's built-in type checker over tsconfig.json and collect its findings."""
    if not REVIEW.typescript_config.is_file():
        return 1, [f"{display_path(REVIEW.typescript_config)}: TypeScript config missing"]
    status, output = _run_bun(["check", "-p", str(REVIEW.typescript_config), "--no-pretty"])
    if status == 0:
        return 0, []
    return status, _normalize_tsc(output)


def _lint_findings() -> tuple[int, list[str]]:
    """Run Bun's built-in JavaScript and TypeScript linter over the tree."""
    status, output = _run_bun(["lint", "--quiet"])
    if status == 0:
        return 0, []
    lines = [line.rstrip() for line in output.splitlines() if line.strip()]
    return status, lines or ["bun lint failed"]


def main(argv: list[str] | None = None) -> int:
    status, issues = _tsc_findings()
    lint_status, lint_issues = _lint_findings()
    issues = [*issues, *lint_issues, *_style_findings()]
    emit_capped(issues, MAX_REPORTED)
    if status or lint_status or issues:
        print(f"[FAIL] TypeScript: {len(issues)} finding(s); fix types, JavaScript lint or TypeScript practice rules")
        return 1
    print("[OK] TypeScript: 0 findings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
