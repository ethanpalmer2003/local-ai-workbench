"""Refuse operating-system specifics outside the explicit Windows and Linux areas."""

import argparse

from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.tools import platform_audit
from scripts.shared.section_output import emit_findings


def main(argv: list[str] | None = None) -> int:
    """Check every tracked authored text file for OS-specific markers outside OS areas."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    scanned = platform_audit.current()
    problems = platform_audit.findings(scanned)
    if problems:
        emit_findings(problems[:MAX_REPORTED])
        if len(problems) > MAX_REPORTED:
            print(f"[WARN] Platform boundaries: pending={len(problems) - MAX_REPORTED}")
        print(f"[FAIL] Platform boundaries: findings={len(problems)} files={len(scanned)}")
        return 1
    print("[OK] Platform boundaries: findings=0 os_areas=windows,linux")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
