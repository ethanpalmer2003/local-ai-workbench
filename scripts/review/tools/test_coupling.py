"""Fail when implementation-pinned patterns in tests exceed the reviewed baseline.

A test that asserts internal mock call arguments or reaches into private VM helpers is easier to
break than an observable behavior test. This check counts three signals per test file and fails
when a file exceeds the committed reviewed baseline. Run `--update` to accept a reviewed change.
"""

import argparse
import json
import re

from scripts.config import project_config as project_cfg
from scripts.shared import file_sets
from scripts.shared.io import atomic
from scripts.shared.io.paths import display_path
from scripts.shared.tables import render_table

BASELINE = project_cfg.REGISTRIES_DIR / "test-coupling-baseline.json"
PATTERNS = (
    ("mock-call", re.compile(r"\bassert_(?:called|any_call|has_calls|not_called)\w*")),
    ("patch-internal", re.compile(r"\bpatch\.object\(")),
    ("vm-internal", re.compile(r"\bvm\.runInContext\(")),
)
TEST_SUFFIXES = frozenset({".py", ".cjs", ".js", ".mjs"})


def _counts(text: str) -> dict[str, int]:
    """Signal counts in one test source, keyed by signal name."""
    return {name: sum(len(pattern.findall(line)) for line in text.splitlines()) for name, pattern in PATTERNS}


def _current() -> dict[str, int]:
    """Reviewed-baseline totals for every tracked test file carrying at least one signal."""
    found: dict[str, int] = {}
    test_prefix = project_cfg.TESTS_DIR.relative_to(project_cfg.BASE_DIR).as_posix() + "/"
    for path in file_sets.files_under(project_cfg.TESTS_DIR, TEST_SUFFIXES):
        relative = display_path(path)
        if not relative.startswith(test_prefix) or not path.is_file():
            continue
        counts = _counts(path.read_text(encoding="utf-8", errors="replace"))
        total = sum(counts.values())
        if total:
            found[relative] = total
    return dict(sorted(found.items()))


def load_baseline() -> dict[str, int]:
    """Accepted test-coupling totals per file, or an empty baseline when none was written."""
    if not BASELINE.is_file():
        return {}
    payload = json.loads(BASELINE.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("files"), dict):
        raise ValueError("Expected a JSON object with a files mapping")
    return {str(path): int(count) for path, count in payload["files"].items()}


def _findings(current: dict[str, int], baseline: dict[str, int]) -> list[str]:
    """Files above the reviewed baseline or new files with any signal."""
    return [
        f"{path}: {count} signal(s), baseline {baseline.get(path, 0)}"
        for path, count in current.items()
        if count > baseline.get(path, 0)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="write current totals as the reviewed baseline")
    args = parser.parse_args(argv)
    current = _current()
    if args.update:
        atomic.write_text(BASELINE, json.dumps({"files": current}, indent=2) + "\n")
        print(f"[OK] test coupling baseline: {len(current)} file(s)")
        return 0
    try:
        baseline = load_baseline()
    except (OSError, ValueError, TypeError) as error:
        print(f"[FAIL] test coupling baseline unreadable: {error}")
        return 1
    findings = _findings(current, baseline)
    if findings:
        print(render_table([[line] for line in findings], ("finding",)))
        print(f"[FAIL] test coupling: {len(findings)} finding(s)")
        return 1
    print(f"[OK] test coupling: {len(current)} file(s) within baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
