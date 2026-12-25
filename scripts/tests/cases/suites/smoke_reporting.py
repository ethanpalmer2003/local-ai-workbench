"""Summarize regression test output and durations for the smoke suite."""

from scripts.tests.shared.paths import test_category

SLOW_CLASS_SECONDS = 4.0


class _Tee:
    """Mirror runner output to the console and the regression log."""

    def __init__(self, *streams) -> None:
        self._streams = streams

    def write(self, data: str) -> int:
        for stream in self._streams:
            stream.write(data)
        return len(data)

    def flush(self) -> None:
        for stream in self._streams:
            stream.flush()

    def isatty(self) -> bool:
        return False

    def __getattr__(self, name: str):
        """pytest reads stream attributes such as encoding and errors."""
        return getattr(self._streams[0], name)


class _PytestRun:
    """Collect per-test durations and outcomes the report files already record."""

    def __init__(self) -> None:
        self.seconds: dict[str, float] = {}
        self.outcomes: list[tuple[str, str, str]] = []
        self.collected = 0
        self.failed = 0

    def pytest_sessionfinish(self, session, exitstatus) -> None:
        """pytest 9 fills testscollected at session finish, not when collection ends."""
        self.collected = session.testscollected
        self.failed = session.testsfailed

    def pytest_runtest_logreport(self, report) -> None:
        self.seconds[report.nodeid] = self.seconds.get(report.nodeid, 0.0) + report.duration
        if report.skipped:
            longrepr = report.longrepr
            reason = longrepr[2] if isinstance(longrepr, tuple) and len(longrepr) >= 3 else str(longrepr)
            self.outcomes.append(("skipped", report.nodeid, str(reason)))
        elif report.failed:
            status = "failure" if report.when == "call" else "error"
            self.outcomes.append((status, report.nodeid, report.longreprtext))
        elif report.when == "call" and report.passed:
            self.outcomes.append(("passed", report.nodeid, ""))


def run_totals(collected: int, failed: int, outcomes: list[tuple[str, str, str]]) -> dict[str, int]:
    """Counts a finished run, so the artifact states them instead of a terminal line that scrolls away."""
    skipped = sum(1 for status, _, _ in outcomes if status == "skipped")
    return {"tests": collected, "passed": collected - failed - skipped, "skipped": skipped, "failed": failed}


def skipped_lines(outcomes: list[tuple[str, str, str]]) -> list[str]:
    """One summary line per distinct skip reason, with its count and owning categories."""
    groups: dict[str, list[str]] = {}
    for status, test_id, detail in outcomes:
        if status == "skipped":
            reason = detail.strip().removeprefix("Skipped: ")
            groups.setdefault(reason, []).append(test_id)
    lines = []
    for reason, test_ids in sorted(groups.items()):
        categories = ", ".join(sorted({test_category(test_id) for test_id in test_ids}))
        lines.append(f"[SUITE] skipped {len(test_ids)} ({categories}): {reason}")
    return lines


def slow_classes(
    seconds: dict[str, float], floor: float = SLOW_CLASS_SECONDS, limit: int = 5
) -> list[tuple[str, float]]:
    """Per-class totals from per-test durations, slowest first, at or over the floor."""
    totals: dict[str, float] = {}
    for nodeid, took in seconds.items():
        parts = nodeid.split("::")
        name = parts[1] if len(parts) > 1 else nodeid
        totals[name] = totals.get(name, 0.0) + took
    ranked = sorted(
        ((name, round(total, 1)) for name, total in totals.items() if total >= floor),
        key=lambda pair: pair[1],
        reverse=True,
    )
    return ranked[:limit]
