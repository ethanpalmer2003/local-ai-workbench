"""Verbatim duplicate blocks through jscpd, with no accepted baseline."""

import argparse
import ast
import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from scripts.review.core.config import REVIEW
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_capped, save_findings

OUTPUT_DIR = REVIEW.jscpd_output_root
REPORT = OUTPUT_DIR / "jscpd-report.json"
EXE = REVIEW.jscpd_tool
MIN_TOKENS = 60
MIN_LINES = 3
TARGETS = ("scripts",)
FORMATS = ("python", "javascript", "markup")
IGNORE = ",".join(
    (
        "**/node_modules/**",
        "**/.venv/**",
        "**/data/**",
        "**/frameworks/**",
        "**/trash/**",
        "**/runs/**",
        "**/__pycache__/**",
        "**/tests/**",
    )
)


def _import_only(fragment: str) -> bool:
    """Whether a clone fragment holds only module imports, with no logic."""
    lines = fragment.splitlines()
    while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith(("def ", "async def ", "class "))):
        lines.pop()
    try:
        tree = ast.parse("\n".join(lines))
    except SyntaxError:
        stripped = [line.strip() for line in lines if line.strip()]
        return bool(stripped) and all(
            line.startswith(("import ", "from ")) or line.startswith((")", ",")) for line in stripped
        )
    if not tree.body:
        return False
    """Header fragments may trail into one assignment. Imports plus that binding carry no logic."""
    kinds = [type(node) for node in tree.body]
    return all(kind in (ast.Import, ast.ImportFrom) for kind in kinds) or (
        all(kind in (ast.Import, ast.ImportFrom) for kind in kinds[:-1]) and kinds[-1] in (ast.Assign, ast.AnnAssign)
    )


def _clone_entries(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Clone entries that report duplicated logic rather than shared imports."""
    return [entry for entry in data.get("duplicates", []) if not _import_only(str(entry.get("fragment", "")))]


def _located(file: dict[str, Any], prefix: str) -> str:
    """One clone side as `path:start-end`, or the bare path when offsets are absent."""
    shown = prefix + str(file["name"]).replace("\\", "/")
    if "start" in file and "end" in file:
        return f"{shown}:{file['start']}-{file['end']}"
    return shown


def pairs(data: dict[str, Any], prefix: str = "scripts/") -> Counter[str]:
    """Located file pairs and how many duplicated logic blocks each shares."""
    counts: Counter[str] = Counter()
    for entry in _clone_entries(data):
        first = _located(entry["firstFile"], prefix)
        second = _located(entry["secondFile"], prefix)
        counts["|".join(sorted({first, second}))] += 1
    return counts


def pair_findings(counts: Counter[str]) -> list[str]:
    """Every pair sharing duplicated logic blocks, worst first."""
    return [
        f"{pair} ({count} block(s))"
        for pair, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        if count > 0
    ]


def run_jscpd(
    targets: tuple[str, ...],
    ignore: str,
    output_dir: Path,
    *,
    min_tokens: int = MIN_TOKENS,
    min_lines: int = MIN_LINES,
    formats: tuple[str, ...] = ("python",),
) -> dict[str, Any] | None:
    """Run jscpd over `targets` into `output_dir` and return its report, or None with the failure printed."""
    if not EXE.is_file():
        print(f"[FAIL] {REVIEW.relative(EXE)} is not installed; run update_frameworks")
        return None
    output_dir.mkdir(parents=True, exist_ok=True)
    report = output_dir / "jscpd-report.json"
    result = subprocess.run(
        [
            str(EXE),
            "--min-tokens",
            str(min_tokens),
            "--min-lines",
            str(min_lines),
            "--reporters",
            "json,silent",
            "--output",
            str(output_dir),
            "--ignore",
            ignore,
            "--format",
            ",".join(formats),
            *targets,
        ],
        cwd=REVIEW.root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1) or not report.is_file():
        print(result.stdout, end="")
        print(result.stderr, end="")
        print(f"[FAIL] jscpd exited {result.returncode}")
        return None
    return json.loads(report.read_text(encoding="utf-8"))


def _scan() -> int:
    """Run jscpd, then fail on any duplicated logic block. Jscpd's own exit code is only about its threshold."""
    data = run_jscpd(TARGETS, IGNORE, OUTPUT_DIR, formats=FORMATS)
    if data is None:
        return 1
    counts = pairs(data)
    statistics = data.get("statistics", {}).get("total", {})
    found = pair_findings(counts)
    emit_capped(found, 20)
    if not found:
        print(
            f"[OK] jscpd: {statistics.get('clones', 0)} clones, "
            f"{float(statistics.get('percentage', 0)):.2f}% duplicated, no duplicated logic"
        )
        return 0
    print(f"[FAIL] {len(found)} pair(s) share duplicate blocks; fold each block into one implementation")
    return 1


def _summary() -> str:
    """What the last report found, without judging it."""
    if not REPORT.is_file():
        return f"no report at {REVIEW.relative(REPORT)}; run the check first"
    data = json.loads(REPORT.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    statistics = data.get("statistics", {}).get("total", {})
    entries = _clone_entries(data)
    lines = [
        f"{statistics.get('clones', 0)} clones, {statistics.get('duplicatedLines', 0)} duplicated lines "
        f"of {statistics.get('lines', 0)} ({float(statistics.get('percentage', 0)):.2f}%), "
        f"{len(entries)} duplicated logic block(s)"
    ]
    for entry in entries[:10]:
        first, second = entry["firstFile"], entry["secondFile"]
        lines.append(
            f"  {str(first['name']).replace(chr(92), '/')}:{first['start']}-{first['end']}  <->  "
            f"{str(second['name']).replace(chr(92), '/')}:{second['start']}-{second['end']}  ({entry['tokens']} tokens)"
        )
    if len(entries) > 10:
        saved = save_findings(
            [
                f"{str(entry['firstFile']['name']).replace(chr(92), '/')}:"
                f"{entry['firstFile']['start']}-{entry['firstFile']['end']}  <->  "
                f"{str(entry['secondFile']['name']).replace(chr(92), '/')}:"
                f"{entry['secondFile']['start']}-{entry['secondFile']['end']}  ({entry['tokens']} tokens)"
                for entry in entries
            ]
        )
        lines.append(f"  ... and {len(entries) - 10} more; full list: {display_path(saved)}")
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true", help="read the last report instead of scanning")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.summary:
        print(_summary())
        return 0
    return _scan()


if __name__ == "__main__":
    raise SystemExit(main())
