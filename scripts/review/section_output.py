"""What a gate section prints: findings only on success, everything on failure."""

import re

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def clean_line(stripped: str) -> bool:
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
        if not clean_line(stripped):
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
        print("\n".join(actionable), flush=True)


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
