"""What a gate section prints: findings only on success, everything on failure.

at or over this a section is named at the end of the run as a potential bottleneck. Layout sits at
about 2.1 s on this box, the commit gate ceiling, so the floor keeps ordinary sections off the list
"""

import argparse
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.io.paths import display_path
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


TAG = re.compile(r"^\[(FAIL|WARN|OK|INFO)\]\s+(.*)$")
FINDING_COLUMN = re.compile(r"^(.*):(\d+):(\d+): (.*)$")
FINDING_LINE = re.compile(r"^(.*):(\d+): (.*)$")
FINDING_FILE = re.compile(r"^(\S+): (.*)$")
FINDING_TRAILING = re.compile(r"^(.+\S) (\S+):(\d+)$")
FINDING_COLUMNS = ("file", "line", "finding")


def _looks_like_path(token: str) -> bool:
    """Whether a token reads as a path: a separator, or a dotted filename segment."""
    return "/" in token or "\\" in token or "." in token.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def _finding_row(issue: str) -> list[str]:
    """One finding as a table row. Every located shape splits into file, line and finding cells.

    `path:line:col: message`, `path:line: message` and a `[FAIL]`-style tag prefix keep their
    file and line in the first cells. `path: message` puts the file first with no line cell.
    A trailing `path:line` splits off a leading message. Anything else is the message cell.
    """
    tag = ""
    match = TAG.match(issue)
    if match:
        tag, issue = f"[{match.group(1)}] ", match.group(2)
    match = FINDING_COLUMN.match(issue)
    if match:
        return [match.group(1), match.group(2), f"{tag}:{match.group(3)}: {match.group(4)}"]
    match = FINDING_LINE.match(issue)
    if match:
        return [match.group(1), match.group(2), f"{tag}{match.group(3)}"]
    match = FINDING_TRAILING.match(issue)
    if match and _looks_like_path(match.group(2)):
        return [match.group(2), match.group(3), f"{tag}{match.group(1)}"]
    match = FINDING_FILE.match(issue)
    if match and _looks_like_path(match.group(1)):
        return [match.group(1), "", f"{tag}{match.group(2)}"]
    return ["", "", issue]


def _finding_rows(issues: Sequence[str]) -> list[list[str]]:
    """Finding strings as table rows, located ones split, the rest carried whole in the finding cell."""
    return [_finding_row(issue) for issue in issues]


def emit_findings(issues: Sequence[str]) -> None:
    """Print findings as one aligned table. Callers keep their own [FAIL]/[OK] summary line after it."""
    if issues:
        print(render_table(_finding_rows(issues), FINDING_COLUMNS))


def collect_findings(
    sources: Iterable[tuple[Path, str]],
    describe: Callable[[Path, str], list[str]],
    *,
    skip: Callable[[Path], bool] | None = None,
) -> list[str]:
    """Run one per-file finder over (path, text) sources and flatten its findings, skipping as asked."""
    found: list[str] = []
    for path, text in sources:
        if skip is not None and skip(path):
            continue
        found.extend(describe(path, text))
    return found


def make_main(label: str, fix: str, scan_fn: Callable[[], list[str]]) -> Callable[..., int]:
    """Build a section entry point with the usual (argv, scan=) shape from its label, fix line and scan."""

    def main(argv: list[str] | None = None, *, scan: Callable[[], list[str]] | None = None) -> int:
        return _section_main(argv, None, label, fix, scan_fn, scan=scan)

    return main


def _section_main(
    argv: list[str] | None,
    description: str | None,
    label: str,
    fix: str,
    scan_fn: Callable[[], list[str]],
    *,
    scan: Callable[[], list[str]] | None = None,
) -> int:
    """One gate section entry point: parse args, scan (or use the injected scan), print the verdict."""
    argparse.ArgumentParser(description=description).parse_args(argv)
    found = scan_fn() if scan is None else scan()
    return _finish_findings(found, label, fix)


def _finish_findings(issues: Sequence[str], label: str, fix: str) -> int:
    """Emit findings and print the section verdict. 1 when anything was found, else 0."""
    emit_findings(issues)
    if issues:
        print(f"[FAIL] {label}: {len(issues)} finding(s); {fix}")
        return 1
    print(f"[OK] {label}: 0 findings")
    return 0


RUN_STAMP = time.time_ns()


def save_findings(issues: Sequence[str], folder: Path | None = None) -> Path:
    """Write the full findings list to this run's report folder and return its path.

    One folder per process under the code_review reports the gate already keeps, so every
    capped listing from one gate run lands side by side and retention prunes runs whole.
    An empty list raises instead of writing a file that says nothing.
    """
    if not issues:
        raise ValueError("save_findings called with no findings; nothing to save")
    directory = folder or project_cfg.component("shared").generated_dir / "code_review" / str(RUN_STAMP)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"findings-{time.time_ns()}.txt"
    target.write_text("\n".join(issues) + "\n", encoding="utf-8")
    return target


def emit_capped(issues: Sequence[str], cap: int, folder: Path | None = None) -> None:
    """Print findings up to `cap`. anything past it is saved whole and its file named."""
    emit_findings(issues[:cap])
    hidden = len(issues) - cap
    if hidden > 0:
        saved = save_findings(issues, folder)
        print(f"[WARN] and {hidden} more finding(s) not shown; full list of {len(issues)}: {display_path(saved)}")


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
