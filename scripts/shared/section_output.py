"""What a gate section prints: findings only on success, everything on failure.

at or over this a section is named at the end of the run as a potential bottleneck. Layout sits at
about 2.1 s on this box, the commit gate ceiling, so the floor keeps ordinary sections off the list
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from scripts.shared.tables import render_table

ANSI = re.compile(r"\x1b\[[0-9;]*m")

SLOW_SECTION_SECONDS = 2.0
MAX_SLOW_LISTED = 5


def _clean_line(stripped: str) -> bool:
    """Whether a section line only reports that nothing was found."""
    return (
        stripped.startswith(("[OK]", "[INFO]", "[SKIP]", "[SCOPE]", "==="))
        or stripped.startswith("0 errors")
        or stripped in ("0", "All checks passed!")
        or "finding(s); a clean tree prints nothing" in stripped
        or "files already formatted" in stripped
        or "unpublishable character" in stripped
        or "British spelling" in stripped
        or stripped.startswith(("Duplications detection:", "JSON report saved to", "time:"))
    )


def skipped(output: str) -> bool:
    """Whether a section reported a skip instead of running: a skip screens nothing, so it is never clean."""
    return any(ANSI.sub("", line).strip().startswith("[SKIP]") for line in output.splitlines())


def actionable_lines(output: str) -> list[str]:
    """The lines of a passing section that carry information beyond a clean verdict.

    A section with nothing to say prints nothing. Repeated-pointer warnings collapse to one
    count line, since the same pointers repeat on every run.
    """
    lines: list[str] = []
    repeated = 0
    for raw in output.splitlines():
        line = ANSI.sub("", raw).rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("[WARN] repeated pointer:"):
            repeated += 1
            continue
        if not _clean_line(stripped):
            lines.append(line)
    if repeated:
        lines.append(f"[WARN] repeated pointers: {repeated}")
    return lines


def emit_section(banner: str, status: int, output: str) -> None:
    """Print one section's result: everything on failure, findings only on success."""
    if status:
        if banner:
            print(banner, flush=True)
        print(output, end="")
        return
    actionable = actionable_lines(output)
    if actionable:
        if banner:
            print(banner, flush=True)
        print(render_table([[line] for line in actionable], ("output",)), flush=True)


def slow_sections(times: Sequence[Mapping[str, Any]]) -> list[tuple[str, float]]:
    """The sections over the slow floor, slowest first, capped so the list stays one line."""
    ranked = sorted(
        (
            (str(item["section"]), float(str(item["seconds"])))
            for item in times
            if float(str(item["seconds"])) >= SLOW_SECTION_SECONDS
        ),
        key=lambda pair: pair[1],
        reverse=True,
    )
    return ranked[:MAX_SLOW_LISTED]


FINDING = re.compile(r"^(.*):(\d+): (.*)$")
FINDING_COLUMNS = ("file", "line", "finding")


def _finding_rows(issues: Sequence[str]) -> list[list[str]]:
    """Finding strings as table rows: `path:line: message` splits, anything else is the message cell."""
    rows: list[list[str]] = []
    for issue in issues:
        match = FINDING.match(issue)
        rows.append([match.group(1), match.group(2), match.group(3)] if match else ["", "", issue])
    return rows


def emit_findings(issues: Sequence[str]) -> None:
    """Print findings as one aligned table. Callers keep their own [FAIL]/[OK] summary line after it."""
    if issues:
        print(render_table(_finding_rows(issues), FINDING_COLUMNS))


def verdict_line(output: str) -> str:
    """The last line a section printed, without its tag: the tally a summary stands on."""
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("[OK]", "[FAIL]", "[WARN]", "[INFO]", "[SKIP]")) and "] " in stripped:
            return stripped.split("] ", 1)[1]
        return stripped
    return ""
