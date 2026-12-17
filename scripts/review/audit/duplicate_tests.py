"""Reject repeated logic blocks across test sources so each test has one owner.

The gate ignores small fixture setup idioms below six lines and sixty tokens. A larger repeated
block fails until it moves into one shared helper or one test.
"""

import argparse
from collections.abc import Callable
from typing import Any

from scripts.review.core.config import REVIEW
from scripts.review.registries.jscpd_report import pairs, run_jscpd
from scripts.shared.section_output import emit_findings

OUTPUT_DIR = REVIEW.generated_root / "jscpd-tests"
TARGET = "scripts/tests/cases"
PREFIX = "scripts/tests/cases/"
IGNORE = ",".join(("**/node_modules/**", "**/__pycache__/**"))
MIN_TOKENS = 60
MIN_LINES = 6


def _findings(data: dict[str, Any]) -> list[str]:
    """One line per file pair sharing a repeated test block, worst first."""
    counts = pairs(data, prefix=PREFIX)
    return [
        f"{pair}: {count} block(s)"
        for pair, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        if count > 0
    ]


def _scan() -> list[str] | None:
    """Run jscpd over the test cases and return the repeated pair lines, or None on tool failure."""
    data = run_jscpd((TARGET,), IGNORE, OUTPUT_DIR, min_tokens=MIN_TOKENS, min_lines=MIN_LINES)
    return None if data is None else _findings(data)


def main(argv: list[str] | None = None, *, scan: Callable[[], list[str] | None] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    found = _scan() if scan is None else scan()
    if found is None:
        print("[FAIL] Test duplicates: jscpd failed")
        return 1
    emit_findings(found)
    if found:
        print(f"[FAIL] Test duplicates: {len(found)} pair(s) share repeated test blocks; consolidate each pair")
        return 1
    print("[OK] Test duplicates: 0 repeated test blocks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
