"""Verbatim duplicate blocks through jscpd, against a reviewed baseline.

pylint's `duplicate-code` needed about forty seconds over `scripts`, so it never ran in the gate and
its dependency was never installed. jscpd finds the same pasted blocks in about 0.1 s, which is what
makes a real check possible instead of an opt-in one.

The floor is deliberately loose: 40 tokens over 3 lines reports a copied helper rather than only a
copied class. Test files are ignored, because a fixture repeating a setup shape is scaffolding rather
than a block worth extracting. That one decision removes 121 of 193 findings.

A finding is a file pair plus how many blocks that pair shares, so a new block in a known pair still
fails. `--update` accepts today's list into the baseline. Review it before doing that.

the wrapper owns the pattern, so a moved install is a one-line change

Python only, and tests excluded: workflow JSON repeats a node block by design, and a test fixture
  repeats a setup shape by design. Neither is a copy anyone should extract

Import-only blocks are skipped: shared imports are normal module setup, not duplicated logic.
"""

import argparse
import ast
import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.section_output import emit_findings

OUTPUT_DIR = project_cfg.STATE_DIR / "generated" / "shared" / "jscpd"
REPORT = OUTPUT_DIR / "jscpd-report.json"
BASELINE = project_cfg.DUPLICATE_BASELINE
EXE = project_cfg.BENCHMARK_TOOLS_DIR / "jscpd" / project_cfg.exe_name("jscpd")
MIN_TOKENS = 40
MIN_LINES = 3
TARGETS = ("scripts",)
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


def import_only(fragment: str) -> bool:
    """Whether a clone fragment holds only module imports, with no logic."""
    lines = fragment.splitlines()
    while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith(("def ", "async def ", "class "))):
        lines.pop()
    try:
        tree = ast.parse("\n".join(lines))
    except SyntaxError:
        return False
    return bool(tree.body) and all(isinstance(node, (ast.Import, ast.ImportFrom)) for node in tree.body)


def clone_entries(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Clone entries that report duplicated logic rather than shared imports."""
    return [entry for entry in data.get("duplicates", []) if not import_only(str(entry.get("fragment", "")))]


def pairs(data: dict[str, Any]) -> Counter[str]:
    """File pairs and how many blocks each shares, keyed as the baseline stores them."""
    counts: Counter[str] = Counter()
    for entry in clone_entries(data):
        first = "scripts/" + str(entry["firstFile"]["name"]).replace("\\", "/")
        second = "scripts/" + str(entry["secondFile"]["name"]).replace("\\", "/")
        counts["|".join(sorted({first, second}))] += 1
    return counts


def load_baseline() -> dict[str, int]:
    if not BASELINE.is_file():
        return {}
    return dict(json.loads(BASELINE.read_text(encoding="utf-8")).get("pairs", {}))


def save_baseline(counts: Counter[str]) -> None:
    BASELINE.write_text(json.dumps({"pairs": dict(sorted(counts.items()))}, indent=1) + "\n", encoding="utf-8")


def findings(counts: Counter[str]) -> list[str]:
    """Pairs whose block count rose, or that the baseline does not hold, worst first."""
    known = load_baseline()
    return [
        f"{pair} ({count} block(s), baseline {known.get(pair, 0)})"
        for pair, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        if count > known.get(pair, 0)
    ]


def run_jscpd(targets: tuple[str, ...], ignore: str, output_dir: Path) -> dict[str, Any] | None:
    """Run jscpd over `targets` into `output_dir` and return its report, or None with the failure printed."""
    if not EXE.is_file():
        print(f"[FAIL] {EXE.relative_to(project_cfg.BASE_DIR).as_posix()} is not installed; run update_frameworks")
        return None
    output_dir.mkdir(parents=True, exist_ok=True)
    report = output_dir / "jscpd-report.json"
    result = subprocess.run(
        [
            str(EXE),
            "--min-tokens",
            str(MIN_TOKENS),
            "--min-lines",
            str(MIN_LINES),
            "--reporters",
            "json,silent",
            "--output",
            str(output_dir),
            "--ignore",
            ignore,
            "--format",
            "python",
            *targets,
        ],
        cwd=project_cfg.BASE_DIR,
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


def scan() -> int:
    """Run jscpd, then fail on a new pair. Jscpd's own exit code is only about its threshold."""
    data = run_jscpd(TARGETS, IGNORE, OUTPUT_DIR)
    if data is None:
        return 1
    counts = pairs(data)
    statistics = data.get("statistics", {}).get("total", {})
    found = findings(counts)
    emit_findings(found[:20])
    if not found:
        print(
            f"[OK] jscpd: {statistics.get('clones', 0)} clones, "
            f"{float(statistics.get('percentage', 0)):.2f}% duplicated, all {len(counts)} pair(s) accepted"
        )
        return 0
    print(f"[FAIL] {len(found)} pair(s) hold a new or larger duplicate block; review, then --update")
    return 1


def summary() -> str:
    """What the last report found, without judging it."""
    if not REPORT.is_file():
        return f"no report at {REPORT.relative_to(project_cfg.BASE_DIR).as_posix()}; run the check first"
    data = json.loads(REPORT.read_text(encoding="utf-8"))
    statistics = data.get("statistics", {}).get("total", {})
    known = load_baseline()
    lines = [
        f"{statistics.get('clones', 0)} clones, {statistics.get('duplicatedLines', 0)} duplicated lines "
        f"of {statistics.get('lines', 0)} ({float(statistics.get('percentage', 0)):.2f}%), "
        f"{len(known)} accepted pair(s)"
    ]
    for entry in data.get("duplicates", [])[:10]:
        first, second = entry["firstFile"], entry["secondFile"]
        lines.append(
            f"  {str(first['name']).replace(chr(92), '/')}:{first['start']}-{first['end']}  <->  "
            f"{str(second['name']).replace(chr(92), '/')}:{second['start']}-{second['end']}  ({entry['tokens']} tokens)"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true", help="read the last report instead of scanning")
    parser.add_argument("--update", action="store_true", help="accept today's pairs into the baseline")
    args = parser.parse_args(argv)
    if args.summary:
        print(summary())
        return 0
    if args.update:
        if not REPORT.is_file():
            print("[FAIL] no report to accept; run the check first")
            return 1
        counts = pairs(json.loads(REPORT.read_text(encoding="utf-8")))
        save_baseline(counts)
        print(f"[OK] accepted {len(counts)} pair(s) into {BASELINE.name}")
        return 0
    return scan()


if __name__ == "__main__":
    raise SystemExit(main())
