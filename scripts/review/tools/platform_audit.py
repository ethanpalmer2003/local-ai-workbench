"""Audit authored text for operating-system specifics outside the platform packages.

Windows 11 and Linux Ubuntu/Mint are the supported targets. OS-specific helpers belong under
`scripts/shared/platform/windows/` or `scripts/shared/platform/linux/`, and OS-specific domain
areas live under path segments named `windows` or `linux`. Every other tracked authored text file
must carry no OS-specific markers. Run without flags to audit the tree.
"""

import argparse
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared import file_sets
from scripts.shared.platform import audit_markers
from scripts.shared.tables import render_table

PLATFORM_ROOT = "scripts/shared/platform/"
OS_DIRS = frozenset({"windows", "linux"})
SKIP_NAMES = frozenset({"uv.lock"})
CATEGORIES: dict[str, str] = {
    "agent-rules": "agent guides and failure rules",
    "harness-blockers": "harness policies, adapters and their tests",
    "os-entrypoints": "batch, shell and PowerShell entry points",
    "documentation": "operator and component guides",
    "tests": "test sources, fixtures and recorded evidence",
    "download-builds": "framework download and native build catalogs",
    "config-bindings": "configuration and host path bindings",
    "benchmarks": "benchmark runners and reports",
    "launchers": "launchers, process and runtime plumbing",
    "review-tools": "review checks, audits and reports",
    "shared-helpers": "shared cross-role helpers",
    "repository-tools": "repository maintenance and reporting tools",
    "other": "authored text outside a named role",
}
MARKERS = audit_markers.MARKERS


def _selected_files() -> list[Path]:
    """Tracked authored text outside generated pages and the OS-specific areas."""
    selected: list[Path] = []
    for path in file_sets.tracked_files():
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        parts = set(Path(relative).parts)
        if relative.startswith(PLATFORM_ROOT) or parts & OS_DIRS or path.name in SKIP_NAMES:
            continue
        if path.name.startswith("GENERATED-"):
            continue
        if path.suffix.lower() not in file_sets.TEXT_SUFFIXES:
            continue
        selected.append(path)
    return sorted(selected)


CATEGORY_RULES = (
    ("harness/", "harness-blockers"),
    (".agents/", "agent-rules"),
    ("notes/", "documentation"),
    ("scripts/tests/", "tests"),
    ("scripts/download/", "download-builds"),
    ("scripts/config/", "config-bindings"),
    ("scripts/benchmarks/", "benchmarks"),
    ("scripts/launchers/", "launchers"),
    ("scripts/review/", "review-tools"),
    ("scripts/shared/", "shared-helpers"),
    ("scripts/tools/", "repository-tools"),
)


def _category(relative: str) -> str:
    """The owning category a path belongs to when carrying OS-specific text."""
    if relative.startswith("bat/") or relative.endswith((".bat", ".sh", ".ps1")):
        return "os-entrypoints"
    for prefix, category in CATEGORY_RULES:
        if relative.startswith(prefix):
            return category
    if "/" not in relative:
        return "documentation"
    return "other"


def _marker_counts(relative: str, text: str) -> dict[str, int]:
    """Count OS-specific markers in one file, including OS-specific entry-point paths."""
    counts = {}
    for name, pattern in MARKERS:
        matches = pattern.findall(text)
        if matches:
            counts[name] = len(matches)
    suffix = Path(relative).suffix.lower()
    if suffix in {".bat", ".ps1"}:
        counts["windows-entrypoint"] = 1
    if suffix == ".sh":
        counts["linux-entrypoint"] = 1
    lowered = Path(relative).name.lower()
    if "windows" in lowered:
        counts["windows-path"] = counts.get("windows-path", 0) + 1
    if "linux" in lowered:
        counts["linux-path"] = counts.get("linux-path", 0) + 1
    return counts


def _scan(paths: list[Path]) -> dict[str, int]:
    """Total OS-specific marker count for every selected file that carries at least one."""
    found: dict[str, int] = {}
    for path in paths:
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        total = sum(_marker_counts(relative, text).values())
        if total:
            found[relative] = total
    return dict(sorted(found.items()))


def current() -> dict[str, int]:
    """OS-specific marker totals for every selected file in the tracked tree."""
    return _scan(_selected_files())


def findings(current: dict[str, int]) -> list[str]:
    """Files carrying OS-specific text outside an explicit Windows or Linux area."""
    return [
        f"{relative}: OS-specific text ({count} match(es)); move it under windows/ or linux/"
        for relative, count in sorted(current.items())
    ]


def main(argv: list[str] | None = None) -> int:
    """Print every file carrying OS-specific text outside the platform areas."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    scanned = current()
    problems = findings(scanned)
    if problems:
        print(render_table([[item] for item in problems], ("finding",)))
        print(f"[FAIL] Platform audit: findings={len(problems)}")
        return 1
    print(f"[OK] Platform audit: findings=0 scanned={len(scanned)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
