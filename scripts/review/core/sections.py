"""Run gate sections, capture their output and report the summary."""

import contextlib
import io
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple, TextIO

from scripts.shared.section_output import actionable_lines, emit_section, skipped, slow_sections, verdict_line

TIMES: list[dict[str, Any]] = []
CONCURRENT = ("types", "inventory", "dead code", "duplicates", "line length", "single-owner tokens", "docs", "spelling")


def _timed[T](name: str, function: Callable[..., T], *args: object) -> T | int:
    """Run one gate section and keep its duration, so history answers cost questions without a rerun.

    A section that raises is a failed section rather than a lost run, so the failure is printed and the
    timing log still records which one it was.
    """
    started = time.perf_counter()
    try:
        status = function(*args)
    except Exception as error:
        print(f"[FAIL] {name} raised {type(error).__name__}: {error}")
        print(traceback.format_exc(), end="")
        status = 1
    TIMES.append({"section": name, "seconds": round(time.perf_counter() - started, 2), "status": status})
    return status


class _ThreadStream(io.TextIOBase):
    """Standard output that a thread can redirect on its own, so concurrent sections do not interleave."""

    def __init__(self, fallback: TextIO) -> None:
        self._fallback = fallback
        self._local = threading.local()

    def write(self, text: str) -> int:
        return self._target().write(text)

    def flush(self) -> None:
        self._target().flush()

    def _target(self) -> TextIO:
        return getattr(self._local, "buffer", None) or self._fallback

    @contextlib.contextmanager
    def collecting(self) -> Iterator[io.StringIO]:
        """Capture this thread's writes into a buffer instead of the terminal."""
        buffer = io.StringIO()
        self._local.buffer = buffer
        try:
            yield buffer
        finally:
            self._local.buffer = None


def _run_alongside(
    name: str, function: Callable[[], int], stream: _ThreadStream, outcomes: dict[str, tuple[int, str]]
) -> None:
    """Run one concurrent section with its output captured, recording its duration and status."""
    started = time.perf_counter()
    try:
        with stream.collecting() as buffer:
            status = function()
    except Exception as error:
        status = 1
        with stream.collecting() as buffer:
            print(f"[FAIL] {name} raised {type(error).__name__}: {error}")
            print(traceback.format_exc(), end="")
    TIMES.append({"section": name, "seconds": round(time.perf_counter() - started, 2), "status": status})
    outcomes[name] = (status, buffer.getvalue())


class Section(NamedTuple):
    """One gate section: its name in the log, the banner above it, the work, and any verdict line."""

    name: str
    banner: str
    run: Callable[[], int]
    after: Callable[[int], None] | None = None


def _show_section(section: Section, status: int, output: str, verbose: bool) -> None:
    """Print one section's transcript in verbose mode, or only its abnormal lines otherwise."""
    if not verbose:
        emit_section(section.banner, status, output)
        return
    if not output.strip():
        return
    if section.banner:
        print(section.banner, flush=True)
    print(output, end="", flush=True)


def _run_sections(sections: list[Section], quiet: bool = False, verbose: bool = False) -> dict[str, str]:
    """Run the sections in table order, starting the expensive independent ones together.

    Each concurrent section writes into its own buffer, so the terminal still reads top to bottom. With
    `quiet`, every section's transcript is kept for the summary instead of printed as it arrives. With
    `verbose`, every section's transcript is printed, including the passing ones.
    """
    outcomes: dict[str, tuple[int, str]] = {}
    alongside = [section for section in sections if section.name in CONCURRENT]
    if len(alongside) > 1:
        stream = _ThreadStream(sys.stdout)
        with contextlib.redirect_stdout(stream):
            workers = [
                threading.Thread(target=_run_alongside, args=(section.name, section.run, stream, outcomes))
                for section in alongside
            ]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
    printed: dict[str, str] = {}
    for section in sections:
        if section.name in outcomes:
            status, output = outcomes[section.name]
        else:
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                status = _timed(section.name, section.run)
            output = buffer.getvalue()
            outcomes[section.name] = (status, output)
        if section.after is not None:
            extra = io.StringIO()
            with contextlib.redirect_stdout(extra):
                section.after(status)
            output += extra.getvalue()
            outcomes[section.name] = (status, output)
        printed[section.name] = output
        if not quiet:
            _show_section(section, status, output, verbose)
    return printed


def _print_summary(printed: dict[str, str]) -> None:
    """One line per section: what it reported, how long it took, and the run's totals."""
    print("\n=== SUMMARY ===")
    print(f"[INFO] {'result':<7}{'section':<22}{'time':>8}  reported")
    for item in TIMES:
        name = str(item["section"])
        result = "FAIL" if item["status"] else "ok"
        reporter = verdict_line(printed.get(name, ""))
        print(f"[INFO] {result:<7}{name:<22}{float(str(item['seconds'])):>7.1f}s  {reporter[:96]}")
    failed = [str(item["section"]) for item in TIMES if item["status"]]
    spent = sum(float(str(item["seconds"])) for item in TIMES)
    print(f"[INFO] {'total':<7}{len(TIMES)} section(s){spent:>9.1f}s  {len(failed)} failed")


def report_sections(printed: dict[str, str] | None = None) -> int:
    """The exit code and the line that explains it: a failing run always names its sections.

    The code comes from the recorded sections and nothing else, so a nonzero exit cannot happen
    without a `[FAIL]` line beside it. Sections that ran and found nothing are named in one
    closing list, so what a run contains stays visible without printing per-section noise.
    A section that reported a skip is not named clean: it screened nothing.
    Sections over the slow floor are named after that list, so a bottleneck is visible without
    opening the timing log.
    """
    failed = [str(item["section"]) for item in TIMES if item["status"]]
    if printed:
        clean_set = {
            str(item["section"])
            for item in TIMES
            if not item["status"]
            and not actionable_lines(printed.get(str(item["section"]), ""))
            and not skipped(printed.get(str(item["section"]), ""))
        }
        clean = [name for name in printed if name in clean_set]
        if clean:
            print(f"[INFO] clean: {', '.join(clean)}")
    slow = slow_sections(TIMES)
    if slow:
        print("slow: " + ", ".join(f"{name} {secs:.1f}s" for name, secs in slow))
    if not failed:
        print("[OK] every section passed")
        return 0
    print(f"[FAIL] {len(failed)} section(s) failed: {', '.join(failed)}")
    return 1


def run_and_report(sections: list[Section], summary: bool, verbose: bool = False) -> dict[str, str]:
    """Run the sections and, when the run asked for it, print the one-line-per-section view."""
    printed = _run_sections(sections, quiet=summary, verbose=verbose)
    if summary:
        _print_summary(printed)
    return printed
