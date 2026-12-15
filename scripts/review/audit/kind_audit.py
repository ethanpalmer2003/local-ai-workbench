"""Audit whether code, labels, folders and data tell the same tests/benchmarks/probes story.

The three kinds: tests assert correctness model-free and write disposable temp output, benchmarks
measure for comparison and write permanent evidence under the benchmark root, probes run live
native checks whose last results are the record. This report flags mismatches in both directions:
benchmark writers inside the test tree, test writers inside the benchmark tree, live-by-nature
probe code filed under ordinary test categories (so its evidence goes to temp), unit-shaped files
inside the probes category, and capability-matrix subjects that no case or runner backs any more.
It only reports. Moving code to match its kind stays a reviewed change.

suite drivers run live targets but their own output is suite evidence by design: the probes they
  drive live under cases/probes, the drivers stay with the suites that schedule them
"""

import importlib
import subprocess
import sys
from pathlib import Path

from scripts.review.core.config import REVIEW
from scripts.shared.cli import report_scan

LIVE_SIGNALS = ("require_native_execution", "start_server", "backend_running", "llama_server_running", "subprocess.run")
SUITE_RUNNERS = frozenset(Path(name) for name in REVIEW.suite_runners)
CASE_WRITER = REVIEW.case_writer
BENCHMARK_WRITER = REVIEW.benchmark_writer


def _kind_of(relative: Path) -> str:
    """The kind a path's folder claims: probes, tests, or benchmarks."""
    return REVIEW.kind_of(relative)


def _findings_for(relative: Path, text: str) -> list[str]:
    """Mismatch lines for one source file, from its folder kind and its writer/live signals.

    `test_`-named files are unit tests wherever they sit, including tests of the run writers
    themselves, so only runnable scripts carry a kind claim worth auditing.

    a run writer is the call that opens a run folder, not the import: temporary-directory unit
      tests mention CasePaths without ever writing evidence
    """
    if relative.name.startswith("test_") or relative in SUITE_RUNNERS:
        return []
    kind = _kind_of(relative)
    found: list[str] = []
    uses_case_writer = CASE_WRITER in text and ".new_run(" in text
    uses_benchmark_writer = BENCHMARK_WRITER in text
    live = any(signal in text for signal in LIVE_SIGNALS)
    shown = relative.as_posix()
    if kind == "tests" and uses_benchmark_writer:
        found.append(f"{shown}: benchmark writer inside the test tree")
    if kind == "benchmarks" and uses_case_writer:
        found.append(f"{shown}: test writer inside the benchmark tree")
    if kind == "tests" and live and uses_case_writer:
        found.append(f"{shown}: live probe by nature filed as a test (evidence goes to temp)")
    if kind == "probes" and not live and not uses_case_writer:
        found.append(f"{shown}: unit-shaped file inside probes (no live signal, no case writer)")
    return found


def _subject_findings() -> list[str]:
    """Capability subjects no case file, benchmark runner, or evidence folder backs any more."""
    try:
        capability_matrix = importlib.import_module("scripts.tools.reporting.capability_matrix")
    except ImportError:
        return []
    found = []
    for subject, _label in capability_matrix.CAPABILITIES:
        case_file = REVIEW.test_cases_root / f"{subject}.py"
        benchmark_file = REVIEW.benchmark_root / f"{subject}.py"
        evidence = [REVIEW.test_output_root / subject, REVIEW.benchmark_output_root / subject]
        if not case_file.is_file() and not benchmark_file.is_file() and not any(path.is_dir() for path in evidence):
            found.append(f"capability subject {subject}: no case, runner, or evidence folder backs it")
    return found


def _import_findings(modules: list[str], run=subprocess.run) -> list[str]:
    """Modules that no longer import.

    Probe and suite entry scripts are imported by no roster: the test registry discovers test
    classes, and these scripts carry none, so an API change rots them silently until the next
    live run. Each import runs in a child process so one hanging module cannot take the audit
    with it.
    """
    found = []
    for module in modules:
        try:
            result = run(
                [sys.executable, "-c", f"import {module}"],
                cwd=REVIEW.root,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            found.append(f"{module}: import did not complete ({error})")
            continue
        if result.returncode != 0:
            tail = (result.stderr or result.stdout).strip().splitlines()
            found.append(f"{module}: import failed ({tail[-1][:160] if tail else 'no output'})")
    return found


def _entry_modules() -> list[str]:
    """Every runnable script under the probes and suites case folders, as dotted modules."""
    modules = []
    prefix = REVIEW.test_cases_root.relative_to(REVIEW.root).as_posix().replace("/", ".")
    for root in (REVIEW.probe_root, REVIEW.suite_root):
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts or path.name == "__init__.py":
                continue
            modules.append(
                prefix + "." + path.relative_to(REVIEW.test_cases_root).with_suffix("").as_posix().replace("/", ".")
            )
    return modules


def _scan() -> list[str]:
    """Every mismatch line across the test and benchmark trees, plus dangling matrix subjects."""
    found: list[str] = []
    for relative, text in REVIEW.python_sources((REVIEW.test_cases_root, REVIEW.benchmark_root)):
        found.extend(_findings_for(relative, text))
    found.extend(_subject_findings())
    modules = _entry_modules()
    found.extend(_import_findings(modules))
    return found


def main() -> int:
    return report_scan(__doc__, _scan)


if __name__ == "__main__":
    raise SystemExit(main())
