"""Typical gate section times: medians over the retained run logs, so no doc quotes a guess.

Each gate run writes its per-section seconds beside the report. `runs` is how many runs the figure
rests on, and it is lower for a section the commit stage defers, because only a push runs those;
`thin` marks a figure from fewer than `ENOUGH_RUNS`, which is one observation rather than a typical
time and moves with whatever that run happened to do.
"""

import argparse
import json
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.tables import render_table

LOG_DIR = project_cfg.STATE_DIR / "logs" / "shared" / "review"
# - below this a median is one or two observations, so the figure is printed but not relied on alone
ENOUGH_RUNS = 3


@dataclass(frozen=True)
class SectionTime:
    section: str
    median_seconds: float
    runs: int

    @property
    def thin(self) -> bool:
        """Whether too few runs sit under this figure for it to read as typical."""
        return self.runs < ENOUGH_RUNS


def summaries(logs_dir: Path | None = None) -> list[dict[str, Any]]:
    """Every retained gate report that still parses; a partial write is skipped, not failed."""
    reports = []
    for path in sorted((logs_dir or LOG_DIR).glob("*.json")):
        try:
            reports.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return reports


def medians(reports: list[dict[str, Any]]) -> list[SectionTime]:
    """One row per section plus the wall and work totals, slowest first."""
    by_section: dict[str, list[float]] = {}
    for report in reports:
        for entry in report.get("sections", []):
            by_section.setdefault(str(entry["section"]), []).append(float(entry["seconds"]))
    rows = [
        SectionTime(section, round(statistics.median(seconds), 2), len(seconds))
        for section, seconds in by_section.items()
    ]
    rows.sort(key=lambda row: row.median_seconds, reverse=True)
    for key in ("total_seconds", "work_seconds"):
        times = [float(report[key]) for report in reports if key in report]
        if times:
            rows.append(SectionTime(key, round(statistics.median(times), 2), len(times)))
    return rows


def report(logs_dir: Path | None = None) -> str:
    """The timing table, for the console or an answer; a thin figure is marked, not hidden."""
    rows = medians(summaries(logs_dir))
    table = render_table(
        [[row.section, f"{row.median_seconds:.2f}", str(row.runs), "thin" if row.thin else ""] for row in rows],
        ["section", "median_s", "runs", "note"],
    )
    thin = [row.section for row in rows if row.thin and row.section not in ("total_seconds", "work_seconds")]
    if thin:
        table += (
            f"\n{len(thin)} of {len(rows) - 2} sections rest on fewer than {ENOUGH_RUNS} runs, so each figure is one "
            "observation rather than a typical time. A deferred section stays thin, because only a push runs it."
        )
    return table


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print machine-readable rows")
    args = parser.parse_args(argv)
    if args.json:
        print(json.dumps([row.__dict__ for row in medians(summaries())], indent=2))
        return 0
    print(report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
