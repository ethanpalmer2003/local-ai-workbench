"""Refuse uncategorized operating-system specifics outside the platform packages."""

import argparse

from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.tools import platform_audit
from scripts.shared.section_output import emit_findings


def main(argv: list[str] | None = None) -> int:
    """Check every tracked authored text file against the reviewed platform categorization."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    scanned = platform_audit.current()
    try:
        baseline = platform_audit.load_baseline()
    except (OSError, ValueError, TypeError) as error:
        print(f"[FAIL] Platform boundaries: baseline unreadable: {error}")
        return 1
    problems = platform_audit.findings(scanned, baseline)
    if problems:
        emit_findings(problems[:MAX_REPORTED])
        if len(problems) > MAX_REPORTED:
            print(f"[WARN] {len(problems) - MAX_REPORTED} further finding(s); run platform_audit to inspect")
        print(f"[FAIL] Platform boundaries: {len(problems)} uncategorized or grown OS-specific file(s)")
        return 1
    print(
        f"[OK] Platform boundaries: {len(scanned)} categorized OS-specific file(s); platform packages own OS bindings"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
