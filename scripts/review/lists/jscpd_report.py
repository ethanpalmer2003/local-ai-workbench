"""Run jscpd over the maintained source, with the ignore list and thresholds in one place.

The tool is installed by `update_frameworks` under the benchmarks component, so this wrapper only
supplies the arguments: which trees to read, what to skip, and the token floor. A floor of 80 tokens
is above what a repeated docstring or a three-line identical branch reaches, so a hit is a block worth
reading rather than boilerplate.

Usage: `python -m scripts.review.lists.jscpd_report` or `bat/checks/review_jscpd.bat`.
"""

import argparse
import json
import subprocess

from scripts.config import project_config as project_cfg

OUTPUT_DIR = project_cfg.STATE_DIR / "generated" / "shared" / "jscpd"
REPORT = OUTPUT_DIR / "jscpd-report.json"
# - the wrapper owns the pattern, so a moved install is a one-line change
EXE = project_cfg.FRAMEWORKS_DIR / "benchmarks" / "jscpd" / "jscpd.exe"
MIN_TOKENS = 80
TARGETS = ("scripts", "notes", "bat", ".agents")
IGNORE = ",".join(
    (
        "**/node_modules/**",
        "**/.venv/**",
        "**/data/**",
        "**/frameworks/**",
        "**/trash/**",
        "**/runs/**",
        "**/__pycache__/**",
    )
)


def summary() -> str:
    """The hit count and worst files from the last report, or why there is none."""
    if not REPORT.is_file():
        return f"no report at {REPORT.relative_to(project_cfg.BASE_DIR).as_posix()}; run the check first"
    data = json.loads(REPORT.read_text(encoding="utf-8"))
    statistics = data.get("statistics", {}).get("total", {})
    lines = [
        f"{statistics.get('clones', 0)} clones, {statistics.get('duplicatedLines', 0)} duplicated lines "
        f"of {statistics.get('lines', 0)} ({float(statistics.get('percentage', 0)):.2f}%)"
    ]
    for entry in data.get("duplicates", [])[:10]:
        # - jscpd reports Windows paths; a reader compares against the tree, which is posix
        first = {key: str(entry["firstFile"][key]).replace("\\", "/") for key in ("name", "start", "end")}
        second = {key: str(entry["secondFile"][key]).replace("\\", "/") for key in ("name", "start", "end")}
        lines.append(
            f"  {first['name']}:{first['start']}-{first['end']}  <->  "
            f"{second['name']}:{second['start']}-{second['end']}  ({entry['tokens']} tokens)"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true", help="read the last report instead of scanning")
    args = parser.parse_args(argv)
    if args.summary:
        print(summary())
        return 0
    if not EXE.is_file():
        print(f"[FAIL] {EXE.relative_to(project_cfg.BASE_DIR).as_posix()} is not installed; run update_frameworks")
        return 1
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            str(EXE),
            "--min-tokens",
            str(MIN_TOKENS),
            "--reporters",
            "json,silent",
            "--output",
            str(OUTPUT_DIR),
            "--ignore",
            IGNORE,
            *TARGETS,
        ],
        cwd=project_cfg.BASE_DIR,
        check=False,
    )
    # - jscpd exits non-zero when its threshold is exceeded; finding clones is the report, not a failure
    if result.returncode not in (0, 1):
        print(f"[FAIL] jscpd exited {result.returncode}")
        return result.returncode
    print(summary())
    print(f"[OUT] {REPORT.relative_to(project_cfg.BASE_DIR).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
