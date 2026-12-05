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


def medians(reports: list[dict[str, Any]], stage: str | None = None) -> list[SectionTime]:
    """One row per section plus the wall and work totals, slowest first.

    A section costs more over every unpushed change than over one commit, so `stage` narrows the
    reports to one hook stage before the median is taken. A report written before the stage was
    recorded is not evidence for either, so it stays out of a narrowed read.
    """
    if stage is not None:
        reports = [report for report in reports if report.get("stage") == stage]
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


def stages(reports: list[dict[str, Any]]) -> list[str]:
    """The hook stages the retained reports name, push last so the widest scope reads at the bottom."""
    found = {str(report["stage"]) for report in reports if report.get("stage")}
    order = {"commit": 0, "manual": 1, "push": 2}
    return sorted(found, key=lambda name: (order.get(name, 1), name))


def report(logs_dir: Path | None = None) -> str:
    """The timing table per stage, for the console or an answer; a thin figure is marked, not hidden."""
    reports = summaries(logs_dir)
    blocks = []
    for stage in stages(reports) or [None]:
        rows = medians(reports, stage)
        heading = f"## {stage}" if stage else "## every retained run"
        table = render_table(
            [[row.section, f"{row.median_seconds:.2f}", str(row.runs), "thin" if row.thin else ""] for row in rows],
            ["section", "median_s", "runs", "note"],
        )
        thin = [row for row in rows if row.thin and row.section not in ("total_seconds", "work_seconds")]
        footer = (
            f"{len(thin)} of {len(rows) - 2} sections rest on fewer than {ENOUGH_RUNS} runs, so each figure is one "
            "observation rather than a typical time. A deferred section stays thin at commit, because only a push "
            "runs it."
            if thin
            else f"every section rests on at least {ENOUGH_RUNS} runs."
        )
        blocks.append("\n".join([heading, "", table, "", footer]))
    missing = f"no retained run records its stage; {len(reports)} report(s) predate that field"
    if not stages(reports) and reports:
        blocks.insert(0, missing)
    return "\n\n".join(blocks)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print machine-readable rows")
    parser.add_argument("--stage", choices=("commit", "push", "manual"), help="only runs from one hook stage")
    args = parser.parse_args(argv)
    if args.json:
        print(json.dumps([row.__dict__ for row in medians(summaries(), args.stage)], indent=2))
        return 0
    print(report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
