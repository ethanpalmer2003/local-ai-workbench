"""Audit authored text for operating-system specifics outside the platform packages.

Windows 11 and Linux Ubuntu/Mint are the supported targets. OS-specific helpers belong under
`scripts/shared/platform/windows/` or `scripts/shared/platform/linux/`, while every remaining file
with OS-specific text is explicitly categorized in `registries/platform-boundaries.json`. Run
without flags to audit uncategorized or grown files, or `--update-baseline` to rewrite the reviewed
entries.
"""

import argparse
import json
import re
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared import file_sets
from scripts.shared.io import atomic
from scripts.shared.tables import render_table

BASELINE = project_cfg.REGISTRIES_DIR / "platform-boundaries.json"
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
MARKERS = (
    (
        "platform-branch",
        re.compile(
            r"\bsys\.platform\b|\bos\.name\b|\bplatform\.system\s*\(|\bIS_WINDOWS\b|"
            r"\bEXE_SUFFIX\b|\bVENV_BIN_NAME\b|\bHSA_RUNTIME_NAME\b|\bprocess\.platform\b"
        ),
    ),
    (
        "windows-specific",
        re.compile(
            r"\bwin32\b|\bWinDLL\b|\bwintypes\b|\bkernel32\b|\badvapi32\b|\bWinError\b|"
            r"\bstartfile\b|\bCREATE_NEW_CONSOLE\b|\bCREATE_NO_WINDOW\b|\btaskkill\b|"
            r"\bwhere\.exe\b|\bvswhere(?:\.exe)?\b|\bcmd\.exe\b|\bpowershell(?:\.exe)?\b|"
            r"\bpwsh\b|\bAppContainer\b|\bMSVC(?:_ROOT|_VERSION)?\b|\bWINDOWS_KITS_ROOT\b|"
            r"\bWINDOWS_SDK_VERSION\b|\bVSWHERE_EXE\b|\bRC_EXE\b|\bvcvarsall\b|"
            r"\bWindows Kits\b|\bLow integrity\b|\blow-integrity\b|\bmklink\b|"
            r"\bProgram Files\b|\bWINDOWS_DATA_DIR\b|\bSystemRoot\b|\bUSERPROFILE\b"
        ),
    ),
    (
        "linux-specific",
        re.compile(
            r"/opt/rocm|libc\.so\.6|\bLD_LIBRARY_PATH\b|hsa-runtime64\.so|libparakeet\.so|"
            r"\bmanylinux\b|\blinux-x64\b|\blinux_amd64\b|/dev/kfd|/usr/lib"
        ),
    ),
)


def _selected_files() -> list[Path]:
    """Tracked authored text outside generated pages and the OS-specific platform packages."""
    selected: list[Path] = []
    for path in file_sets.tracked_files():
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        parts = set(Path(relative).parts)
        if relative.startswith(PLATFORM_ROOT) or parts & OS_DIRS or path.name in SKIP_NAMES:
            continue
        if relative == "scripts/review/registries/platform-boundaries.json":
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
    """The reviewed category a path belongs to when it still carries OS-specific text."""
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


def _baseline_payload(current: dict[str, int]) -> dict[str, object]:
    return {
        "categories": CATEGORIES,
        "files": {
            relative: {"category": _category(relative), "count": count} for relative, count in sorted(current.items())
        },
    }


def load_baseline(path: Path | None = None) -> dict[str, dict[str, object]]:
    """Read and validate the reviewed categorizations, or return an empty map when absent."""
    source = BASELINE if path is None else path
    if not source.is_file():
        return {}
    payload = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("files"), dict):
        raise ValueError("Expected a JSON object with a files mapping")
    entries: dict[str, dict[str, object]] = {}
    for relative, entry in payload["files"].items():
        if not isinstance(entry, dict):
            raise ValueError(f"Expected an object for {relative}")
        category = entry.get("category")
        count = entry.get("count")
        if not isinstance(category, str) or category not in CATEGORIES:
            raise ValueError(f"Unknown category for {relative}: {category!r}")
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise ValueError(f"Invalid match count for {relative}: {count!r}")
        entries[str(relative)] = {"category": category, "count": count}
    return entries


def findings(current: dict[str, int], baseline: dict[str, dict[str, object]]) -> list[str]:
    """Files with uncategorized OS-specific text or a count above their reviewed baseline."""
    found: list[str] = []
    for relative, count in sorted(current.items()):
        entry = baseline.get(relative)
        if entry is None:
            found.append(f"{relative}: uncategorized OS-specific text ({count} match(es))")
        elif count > int(entry["count"]):
            found.append(f"{relative}: OS-specific markers grew from {entry['count']} to {count}")
    return found


def _summary_rows(current: dict[str, int], baseline: dict[str, dict[str, object]]) -> list[list[str]]:
    """One row per reviewed category with its file and match totals."""
    rows: list[list[str]] = []
    for category in CATEGORIES:
        paths = [relative for relative, entry in baseline.items() if entry["category"] == category]
        if not paths:
            continue
        matches = sum(current.get(relative, 0) for relative in paths)
        rows.append([category, str(len(paths)), str(matches), CATEGORIES[category]])
    return rows


def main(argv: list[str] | None = None) -> int:
    """Print the categorized platform audit and fail on uncategorized or grown files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true", help="write current files as the reviewed baseline")
    args = parser.parse_args(argv)
    scanned = current()
    if args.update_baseline:
        atomic.write_text(BASELINE, json.dumps(_baseline_payload(scanned), indent=2) + "\n")
        print(f"[OK] platform audit baseline: {len(scanned)} file(s)")
        return 0
    try:
        baseline = load_baseline()
    except (OSError, ValueError, TypeError) as error:
        print(f"[FAIL] Platform audit baseline unreadable: {error}")
        return 1
    rows = _summary_rows(scanned, baseline)
    if rows:
        print(render_table(rows, ("category", "files", "matches", "scope")))
    problems = findings(scanned, baseline)
    if problems:
        print(render_table([[item] for item in problems], ("finding",)))
        print(f"[FAIL] Platform audit: {len(problems)} uncategorized or grown file(s)")
        return 1
    print(f"[OK] Platform audit: {len(scanned)} categorized OS-specific file(s), none uncategorized")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
