"""Audit whether code, labels, folders and data tell the same tests/benchmarks/probes story.

The three kinds: tests assert correctness model-free and write disposable temp output, benchmarks
measure for comparison and write permanent evidence under the benchmark root, probes run live
native checks whose last results are the record. This report flags mismatches in both directions:
benchmark writers inside the test tree, test writers inside the benchmark tree, live-by-nature
probe code filed under ordinary test categories (so its evidence goes to temp), unit-shaped files
inside the probes category, and capability-matrix subjects that no case or runner backs any more.
It only reports. Moving code to match its kind stays a reviewed change.
"""

import argparse
import subprocess
import sys
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.tools.reporting import capability_matrix

LIVE_SIGNALS = ("require_native_execution", "start_server", "backend_running", "llama_server_running", "subprocess.run")
# suite drivers run live targets but their own output is suite evidence by design: the probes they
#   drive live under cases/probes, the drivers stay with the suites that schedule them
SUITE_RUNNERS = frozenset(
    {
        Path("tests/cases/suites/frameworks_smoke.py"),
        Path("tests/cases/suites/live_frameworks.py"),
        Path("tests/cases/suites/quick_validation.py"),
    }
)
CASE_WRITER = "CasePaths"
BENCHMARK_WRITER = "BenchmarkPaths"


def kind_of(relative: Path) -> str:
    """The kind a path's folder claims: probes, tests, or benchmarks."""
    parts = relative.parts
    if parts[:1] == ("benchmarks",):
        return "benchmarks"
    if parts[:3] == ("tests", "cases", "probes"):
        return "probes"
    if parts[:2] == ("tests", "cases"):
        return "tests"
    return "other"


def findings_for(relative: Path, text: str) -> list[str]:
    """Mismatch lines for one source file, from its folder kind and its writer/live signals.

    `test_`-named files are unit tests wherever they sit, including tests of the run writers
    themselves, so only runnable scripts carry a kind claim worth auditing.
    """
    if relative.name.startswith("test_") or relative in SUITE_RUNNERS:
        return []
    kind = kind_of(relative)
    found: list[str] = []
    # a run writer is the call that opens a run folder, not the import: temporary-directory unit
    #   tests mention CasePaths without ever writing evidence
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


def subject_findings() -> list[str]:
    """Capability subjects no case file, benchmark runner, or evidence folder backs any more."""
    found = []
    for subject, _label in capability_matrix.CAPABILITIES:
        case_file = project_cfg.TEST_CASES_DIR / f"{subject}.py"
        benchmark_file = project_cfg.SCRIPTS_DIR / "benchmarks" / f"{subject}.py"
        evidence = [project_cfg.TEST_OUTPUT_DIR / subject, project_cfg.BENCHMARK_OUTPUT_DIR / subject]
        if not case_file.is_file() and not benchmark_file.is_file() and not any(path.is_dir() for path in evidence):
            found.append(f"capability subject {subject}: no case, runner, or evidence folder backs it")
    return found


def import_findings(modules: list[str], run=subprocess.run) -> list[str]:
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
                cwd=project_cfg.BASE_DIR,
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


def entry_modules() -> list[str]:
    """Every runnable script under the probes and suites case folders, as dotted modules."""
    modules = []
    for root in (project_cfg.TEST_CASES_DIR / "probes", project_cfg.TEST_CASES_DIR / "suites"):
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts or path.name == "__init__.py":
                continue
            modules.append(
                "scripts.tests.cases."
                + path.relative_to(project_cfg.TEST_CASES_DIR).with_suffix("").as_posix().replace("/", ".")
            )
    return modules


def scan() -> list[str]:
    """Every mismatch line across the test and benchmark trees, plus dangling matrix subjects."""
    found: list[str] = []
    roots = (
        (project_cfg.SCRIPTS_DIR / "tests" / "cases", project_cfg.SCRIPTS_DIR),
        (project_cfg.SCRIPTS_DIR / "benchmarks", project_cfg.SCRIPTS_DIR),
    )
    for root, scripts_root in roots:
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts or path.name == "__init__.py":
                continue
            relative = path.relative_to(scripts_root)
            found.extend(findings_for(relative, path.read_text(encoding="utf-8", errors="replace")))
    found.extend(subject_findings())
    modules = entry_modules()
    found.extend(import_findings(modules))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    for line in scan():
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
