"""Report near-duplicate blocks across test sources, so superseded tests can be pruned by hand.

The duplicate gate excludes tests on purpose: a fixture repeating a setup shape is scaffolding, not
a block worth extracting. That also hides test bloat. This report runs the same scan over the test
cases alone and lists the file pairs sharing blocks, worst first. It only reports. Deleting a test
stays a judgment call, made in the open with a justification in the commit that removes it.
"""

import argparse
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.review.registries.jscpd_report import pairs, run_jscpd

OUTPUT_DIR = project_cfg.STATE_DIR / "generated" / "shared" / "jscpd-tests"
TARGET = "scripts/tests/cases"
IGNORE = ",".join(("**/node_modules/**", "**/__pycache__/**"))


def summarize(data: dict[str, Any]) -> list[str]:
    """One line per file pair sharing blocks, worst first, plus the clone total."""
    counts = pairs(data)
    statistics = data.get("statistics", {}).get("total", {})
    lines = [
        f"{pair}: {count} block(s)" for pair, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    lines.append(f"{statistics.get('clones', 0)} clone(s) in {len(counts)} pair(s); prune by hand with a stated reason")
    return lines


def scan() -> int:
    """Run jscpd over the test cases and print the pairs. The report is the deliverable."""
    data = run_jscpd((TARGET,), IGNORE, OUTPUT_DIR)
    if data is None:
        return 1
    for line in summarize(data):
        print(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    return scan()


if __name__ == "__main__":
    raise SystemExit(main())
