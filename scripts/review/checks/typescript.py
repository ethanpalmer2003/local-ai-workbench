"""TypeScript check: tsc over the configured checkJs modules plus deterministic source rules.

`tsconfig.json` selects the workbench UI modules checked through JSDoc and the Pi TypeScript
extensions. The source rules reject type assertions, explicit `any`, and `console.log` in
maintained TypeScript files.
"""

import re
import shutil
import subprocess
from pathlib import Path

from scripts.review.core.config import REVIEW
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.file_sets import maintained_files
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_findings

TSC_LINE = re.compile(r"^(.+?)\((\d+),(\d+)\): (?:error|warning) (TS\d+): (.*)$")
ASSERTION = re.compile(r"\bas\s+(?:[A-Z][A-Za-z0-9_$.]*(?:<[^>]+>)?|string|number|boolean|unknown|any|const)\b")
ANY_ANNOTATION = re.compile(r":\s*any\b")
CONSOLE_LOG = re.compile(r"\bconsole\.log\s*\(")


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


def _style_findings() -> list[str]:
    """Deterministic TypeScript practice findings outside the tests tree."""
    files = [
        path
        for path in maintained_files()
        if path.suffix in {".ts", ".tsx"} and not display_path(path).startswith(REVIEW.test_prefix)
    ]
    return [finding for path in files for finding in _practice_issues(path)]


def _tsc_findings() -> tuple[int, list[str]]:
    """Run tsc from the configured tool and collect its findings."""
    node = shutil.which("node")
    missing: list[str] = []
    if node is None:
        missing.append("node: TypeScript runtime missing; expected on PATH")
    if not REVIEW.typescript_tool.is_file():
        missing.append(f"{display_path(REVIEW.typescript_tool)}: TypeScript tool missing")
    if not REVIEW.typescript_config.is_file():
        missing.append(f"{display_path(REVIEW.typescript_config)}: TypeScript config missing")
    if missing or node is None:
        return 1, [*missing, "TypeScript: run update_frameworks --only benchmarks/typescript"]
    result = subprocess.run(
        [node, str(REVIEW.typescript_tool), "-p", str(REVIEW.typescript_config), "--pretty", "false"],
        cwd=REVIEW.root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=120,
    )
    return result.returncode, _normalize_tsc(result.stdout + "\n" + result.stderr)


def main(argv: list[str] | None = None) -> int:
    status, issues = _tsc_findings()
    issues = [*issues, *_style_findings()]
    emit_findings(issues[:MAX_REPORTED])
    if len(issues) > MAX_REPORTED:
        print(f"[WARN] {len(issues) - MAX_REPORTED} further findings; output bounded at {MAX_REPORTED}")
    if status or issues:
        print(f"[FAIL] TypeScript: {len(issues)} finding(s); fix types or TypeScript practice rules")
        return 1
    print("[OK] TypeScript: checkJs, extensions and practice rules pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
