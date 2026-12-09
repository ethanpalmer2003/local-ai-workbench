"""Run the repository structure, type and size/complexity reviews."""

import argparse
import contextlib
import io
import json
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple, TextIO

from scripts.benchmarks import audit_timing
from scripts.config import project_config as project_cfg
from scripts.config import trash
from scripts.review import output_lines
from scripts.review.audit import inventory_code, package_audit, package_markers
from scripts.review.audit.private_scan import run_private_audit
from scripts.review.checks import (
    annotations,
    bare_any,
    comments,
    dead_code,
    docs,
    dynamic_imports,
    expression,
    frontend_wiring,
    layout,
    line_length,
    model_references,
    nested_calls,
    network_timeouts,
    overlay_access,
    owned_tokens,
    semicolons,
    spellings,
    typography,
    walrus,
)
from scripts.review.lists import hardcoded_paths, jscpd_report, taxonomies
from scripts.review.reuse import ENV_SECTIONS, LOCAL_SECTIONS, PUSH_ONLY_SECTIONS, committed_sections, touched_sections
from scripts.shared import consent, file_sets
from scripts.shared.captured import print_on_failure
from scripts.shared.file_sets import GitError, NoUpstreamError, changed_since_upstream, staged_since_head
from scripts.shared.import_graph import (
    REACH_DEPTH,
    find_affected_modules,
    git_module_files,
    import_graph,
    module_names,
    module_paths,
)
from scripts.tools.maintenance import cleanup, local_state
from scripts.tools.maintenance.state_cleanup import prune_generated

# installed trees, weights, trash and run evidence hold no prose the spelling check owns
SPELL_EXCLUDED = tuple(
    f"{path.relative_to(project_cfg.BASE_DIR).as_posix()}/"
    for path in (project_cfg.DATA_DIR, project_cfg.FRAMEWORKS_DIR, trash.trash_root(), *project_cfg.EVIDENCE_DIRS)
)
TIMES: list[dict[str, Any]] = []
# basedpyright threads on the whole project: six measured fastest on this 12-core box, at about two thirds
#   of one thread
TYPE_THREADS = 6
# wall clock from the first section to the last, since concurrent sections sum to more than the wait
_started_at = 0.0
# which stage wrote this run: a section costs more over every unpushed change than over one commit
_stage = "manual"
# the paths this run judged, recorded so the push stage can reuse a green commit run for the same set
_checked: list[str] = []


def _spelling_targets() -> list[str]:
    """Tracked Python and Markdown only. Generated evidence and vendors stay out of the dictionary."""
    listed = subprocess.run(
        ["git", "-C", str(project_cfg.BASE_DIR), "ls-files", "*.py", "*.md"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()
    return [item for item in listed if item and not item.startswith(SPELL_EXCLUDED)]


def spelling_check(paths: list[str] | None = None) -> int:
    """Codespell over the change at edit time and the whole tree at push."""
    checker = project_cfg.VENV_DIR / "Scripts" / "codespell.exe"
    # the same suffix vocabulary as the text checks: an imported patch keeps the upstream spelling
    targets = [path for path in paths if file_sets.is_text(path)] if paths else _spelling_targets()
    status = 0
    for start in range(0, len(targets), 80):
        status |= subprocess.run(
            [str(checker), "--ignore-words=.codespell-ignore.txt", "--count", *targets[start : start + 80]],
            cwd=project_cfg.BASE_DIR,
            check=False,
        ).returncode
    return status


def privacy_check(paths: list[str]) -> int:
    """Screen the change, or every tracked file when the list is empty, through the overlay."""
    return run_private_audit(list(paths))


def security_audit() -> tuple[int, str]:
    """Advisory count for the installed environment. An unreachable feed is a warning, not a defect."""
    checker = project_cfg.VENV_DIR / "Scripts" / "pip-audit.exe"
    result = subprocess.run(
        [str(checker), "--local", "--progress-spinner", "off", "--format", "json"],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        return 0, "[WARN] Advisory feed unreachable; nothing was checked"
    findings = sum(len(dep.get("vulns") or []) for dep in report.get("dependencies", []))
    if not findings:
        return 0, "[OK] No known advisories"
    return 1, f"[FAIL] {findings} known advisor{'y' if findings == 1 else 'ies'} in the installed environment"


def declaration_check() -> int:
    """deptry: every import is covered by a declared dependency, and no declaration is unused."""
    checker = project_cfg.VENV_DIR / "Scripts" / "deptry.exe"
    result = subprocess.run(
        [str(checker), "scripts"], cwd=project_cfg.BASE_DIR, capture_output=True, text=True, check=False
    )
    print_on_failure(result)
    return result.returncode


def lock_check() -> int:
    """The lock issues, printed where they are found, so one status reaches the timing log."""
    issues = package_audit.lock_issues()
    for issue in issues[:10]:
        print(f"[FAIL] {issue}")
    print("[OK] uv.lock matches pyproject" if not issues else f"[FAIL] {len(issues)} lock issue(s)")
    return int(bool(issues))


def timing_contract_check() -> int:
    """Every benchmark that measures time uses the shared contract or names why it does not."""
    unreviewed = [row for row in audit_timing.inventory() if row["scope"] == "UNREVIEWED"]
    for row in unreviewed:
        print(f"[FAIL] {row['source']}: measures time without BenchmarkLifecycle; classify it in audit_timing")
    if not unreviewed:
        print(f"[OK] Timing contract: {len(audit_timing.inventory())} module(s), every one classified")
    return 1 if unreviewed else 0


def lint_check() -> int:
    """ruff lint: the configured rule set, including the McCabe limit."""
    checker = project_cfg.VENV_DIR / "Scripts" / "ruff.exe"
    result = subprocess.run(
        [str(checker), "check", "--config", str(project_cfg.BASE_DIR / "pyproject.toml"), "."],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    print_on_failure(result)
    return result.returncode


def format_check(paths: list[str] | None = None) -> int:
    """ruff format --check over the tree, or over the change when the edit level passes paths."""
    checker = project_cfg.VENV_DIR / "Scripts" / "ruff.exe"
    targets = list(paths) if paths else ["."]
    result = subprocess.run(
        [str(checker), "format", "--check", "--config", str(project_cfg.BASE_DIR / "pyproject.toml"), *targets],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    print_on_failure(result)
    return result.returncode


def type_check() -> int:
    """basedpyright over the whole project. The slowest section, so it runs at push only."""
    print("\n=== TYPE CHECK ===", flush=True)
    checker = project_cfg.VENV_DIR / "Scripts" / "basedpyright.exe"
    try:
        result = subprocess.run(
            [str(checker), "--level", "error", "--threads", str(TYPE_THREADS)],
            cwd=project_cfg.BASE_DIR,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as error:
        print(f"[FAIL] Could not run basedpyright at {checker}: {error}")
        return 1
    # captured, so the section's output lands in its own buffer rather than straight on the terminal
    print(result.stdout, end="", flush=True)
    print(result.stderr, end="", flush=True)
    return result.returncode


def scoped_type_check(paths: list[str]) -> int:
    """basedpyright on what the change reaches: its modules and their direct importers.

    Anything further away cannot have been broken by this change, and the full project runs at push.
    A reach covering most of the tree costs less as one whole-project run, so it falls back to that.
    """
    print("\n=== TYPE CHECK ===", flush=True)
    modules = module_names(paths)
    known = git_module_files()
    if not modules:
        return 0
    reachable = find_affected_modules(import_graph(), modules, depth=REACH_DEPTH)
    if len(reachable) * 2 > len(known):
        return type_check()
    checker = project_cfg.VENV_DIR / "Scripts" / "basedpyright.exe"
    targets = module_paths(reachable)
    print(f"[SCOPE] types: {len(targets)} of {len(known)} modules, the change and its direct importers")
    try:
        return subprocess.run(
            [str(checker), "--level", "error", *targets], cwd=project_cfg.BASE_DIR, check=False
        ).returncode
    except OSError as error:
        print(f"[FAIL] Could not run basedpyright at {checker}: {error}")
        return 1


def inventory_check(counts: dict[str, int], paths: list[str] | None = None) -> int:
    """Folder and function inventory. It writes a report, so it runs at push only."""
    print("\n=== REPOSITORY INVENTORY ===", flush=True)
    return inventory_code.main(counts, None if paths is None else [project_cfg.BASE_DIR / path for path in paths])


def advisory_check() -> int:
    """Installed-package advisories. The only section that needs the network, so it runs at push only."""
    print("\n=== DEPENDENCY ADVISORIES ===", flush=True)
    status, note = security_audit()
    print(note)
    return status


def timed[T](name: str, function: Callable[..., T], *args: object) -> T | int:
    """Run one gate section and keep its duration, so history answers cost questions without a rerun.

    A section that raises is a failed section rather than a lost run, so the failure is printed and the
    timing log still records which one it was.
    """
    started = time.perf_counter()
    try:
        status = function(*args)
    except Exception as error:  # - a broken section must not take the whole gate down with it
        print(f"[FAIL] {name} raised {type(error).__name__}: {error}")
        status = 1
    TIMES.append({"section": name, "seconds": round(time.perf_counter() - started, 2), "status": status})
    return status


# sections that share nothing and mostly wait rather than compute, so they run together and print in order
CONCURRENT = ("types", "inventory", "dead code", "duplicates", "line length", "single-owner tokens", "docs", "spelling")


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


def run_alongside(
    name: str, function: Callable[[], int], stream: _ThreadStream, outcomes: dict[str, tuple[int, str]]
) -> None:
    """Run one concurrent section with its output captured, recording its duration and status."""
    started = time.perf_counter()
    try:
        with stream.collecting() as buffer:
            status = function()
    except Exception as error:  # - a section that raises is a failed section, not a lost thread
        status = 1
        with stream.collecting() as buffer:
            print(f"[FAIL] {name} raised {type(error).__name__}: {error}")
    TIMES.append({"section": name, "seconds": round(time.perf_counter() - started, 2), "status": status})
    outcomes[name] = (status, buffer.getvalue())


class Section(NamedTuple):
    """One gate section: its name in the log, the banner above it, the work, and any verdict line."""

    name: str
    banner: str
    run: Callable[[], int]
    after: Callable[[int], None] | None = None


ANSI = re.compile(r"\x1b\[[0-9;]*m")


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


def _actionable_lines(output: str) -> list[str]:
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


def _emit(section: Section, status: int, output: str) -> None:
    """Print one section's result: everything on failure, findings only on success."""
    if status:
        if section.banner:
            print(section.banner, flush=True)
        print(output, end="")
        return
    actionable = _actionable_lines(output)
    if actionable:
        if section.banner:
            print(section.banner, flush=True)
        print("\n".join(actionable), flush=True)


def run_sections(sections: list[Section], quiet: bool = False) -> dict[str, str]:
    """Run the sections in table order, starting the expensive independent ones together.

    Each concurrent section writes into its own buffer, so the terminal still reads top to bottom. With
    `quiet`, every section's transcript is kept for the summary instead of printed as it arrives.
    """
    outcomes: dict[str, tuple[int, str]] = {}
    alongside = [section for section in sections if section.name in CONCURRENT]
    if len(alongside) > 1:
        stream = _ThreadStream(sys.stdout)
        with contextlib.redirect_stdout(stream):
            workers = [
                threading.Thread(target=run_alongside, args=(section.name, section.run, stream, outcomes))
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
                status = timed(section.name, section.run)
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
            _emit(section, status, output)
    return printed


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


def print_summary(printed: dict[str, str]) -> None:
    """One line per section: what it reported, how long it took, and the run's totals."""
    print("\n=== SUMMARY ===")
    print(f"{'result':<7}{'section':<22}{'time':>8}  reported")
    for item in TIMES:
        name = str(item["section"])
        result = "FAIL" if item["status"] else "ok"
        reporter = verdict_line(printed.get(name, ""))
        print(f"{result:<7}{name:<22}{float(str(item['seconds'])):>7.1f}s  {reporter[:96]}")
    failed = [str(item["section"]) for item in TIMES if item["status"]]
    spent = sum(float(str(item["seconds"])) for item in TIMES)
    print(f"{'total':<7}{len(TIMES)} section(s){spent:>9.1f}s  {len(failed)} failed")


def report_sections(printed: dict[str, str] | None = None) -> int:
    """The exit code and the line that explains it: a failing run always names its sections.

    The code comes from the recorded sections and nothing else, so a nonzero exit cannot happen
    without a `[FAIL]` line beside it. Sections that ran and found nothing are named in one
    closing list, so what a run contains stays visible without printing per-section noise.
    """
    failed = [str(item["section"]) for item in TIMES if item["status"]]
    if printed:
        clean_set = {
            str(item["section"])
            for item in TIMES
            if not item["status"] and not _actionable_lines(printed.get(str(item["section"]), ""))
        }
        clean = [name for name in printed if name in clean_set]
        if clean:
            print(f"clean: {', '.join(clean)}")
    if not failed:
        print("[OK] every section passed")
        return 0
    print(f"[FAIL] {len(failed)} section(s) failed: {', '.join(failed)}")
    return 1


def run_and_report(sections: list[Section], summary: bool) -> dict[str, str]:
    """Run the sections and, when the run asked for it, print the one-line-per-section view."""
    printed = run_sections(sections, quiet=summary)
    if summary:
        print_summary(printed)
    return printed


def write_timings() -> Path:
    """One file per gate run under the prunable logs folder. A run's own sections sit inside it."""
    folder = project_cfg.STATE_DIR / "logs" / "shared" / "review"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{time.time_ns()}.json"
    # a rewritten history has no upstream to compare against yet, and that is not a failed run
    try:
        dirty = bool(changed_since_upstream())
    except NoUpstreamError:
        dirty = True
    path.write_text(
        json.dumps(
            {
                "commit": (file_sets.git_text_or_none("rev-parse", "HEAD") or "").strip(),
                "tree": (file_sets.git_text_or_none("write-tree") or "").strip(),
                "changed": sorted(set(_checked)),
                "stage": _stage,
                "dirty": dirty,
                "total_seconds": round(time.perf_counter() - _started_at, 2),
                "work_seconds": round(sum(item["seconds"] for item in TIMES), 2),
                "sections": TIMES,
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    return path


def dead_code_targets(changed: list[str]) -> list[str]:
    """The dead-code verdict reads the change set with deletions kept.

    Every other code check reads a file that still exists, so a deleted path gives it nothing. The
    dead-code verdict is the opposite: deleting a module is how a definition in a surviving file loses
    its last reader, and the scan may be skipped only if every path it is given still has its upstream
    names, which a deleted path never does.
    """
    return [path for path in changed if path.endswith(".py")]


def _flag(argv: list[str], name: str) -> bool:
    return name in argv


def touched_gate(
    argv: list[str] | None = None,
    changed: list[str] | None = None,
    pushing: bool = False,
    reuse: set[str] | None = None,
) -> int:
    """Run only the sections the change reaches, cheapest first.

    At the commit stage the push-only sections are dropped, so a local commit stays cheap. The push
    stage runs every section and is where a type error, an over-cap file or a dead definition lands.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    changed = changed_since_upstream() if changed is None else changed
    # a rename leaves the old name in the change set, and a deleted file has nothing to read
    existing = [path for path in changed if (project_cfg.BASE_DIR / path).is_file()]
    python_files = [path for path in existing if path.endswith(".py")]
    # the orphan half reads the tracked file list, so it is worth running only when data moved
    data_changed = any(Path(path).suffix.lower() in {".json", ".yaml", ".yml"} for path in changed)
    selected = touched_sections(changed)
    selected |= ENV_SECTIONS if pushing else {"local state"}
    reused = set(reuse or ())
    if pushing and reused:
        print(f"[GATE] reusing {len(reused)} section(s) green at commit: {', '.join(sorted(reused))}", flush=True)
        selected -= reused
    deferred = selected & PUSH_ONLY_SECTIONS
    if not pushing:
        selected -= PUSH_ONLY_SECTIONS
    print(f"=== TOUCHED: {', '.join(sorted(selected))} ===", flush=True)
    if deferred and not pushing:
        print(f"[DEFER] to push: {', '.join(sorted(deferred))}", flush=True)
    table = (
        ("layout", "=== LAYOUT ===", layout.main),
        ("local state", "\n=== LOCAL STATE ===", local_state.main),
        ("single-owner tokens", "\n=== SINGLE-OWNER TOKENS ===", lambda: owned_tokens.main([])),
        ("docs", "\n=== DOCUMENTATION ===", lambda: docs.main([])),
        ("model references", "\n=== MODEL REFERENCE DRIFT ===", model_references.main),
        ("front-end wiring", "\n=== FRONT-END WIRING ===", frontend_wiring.main),
        ("network timeouts", "\n=== NETWORK TIMEOUTS ===", lambda: network_timeouts.main(python_files)),
        ("overlay access", "\n=== OVERLAY ACCESS ===", lambda: overlay_access.main(python_files)),
        ("package markers", "\n=== PACKAGE MARKERS ===", lambda: package_markers.main([])),
        ("private data", "\n=== PRIVATE DATA ===", lambda: privacy_check(existing)),
        ("lint", "\n=== LINT ===", lint_check),
        ("types", "", lambda: scoped_type_check(existing)),
        ("formatting", "\n=== PYTHON FORMATTING ===", lambda: format_check(python_files)),
        ("inventory", "", lambda: inventory_check({}, python_files)),
        ("typography", "\n=== TYPOGRAPHIC PUNCTUATION ===", lambda: typography.main(existing)),
        ("semicolons", "\n=== PROSE SEMICOLONS ===", lambda: semicolons.main(existing)),
        ("comments", "\n=== COMMENTS ===", lambda: comments.main(python_files)),
        ("annotations", "\n=== ANNOTATION COMPLEXITY ===", lambda: annotations.main(python_files)),
        ("line length", "\n=== LINE LENGTH ===", lambda: line_length.main(python_files)),
        ("bare any", "\n=== BARE ANY ===", lambda: bare_any.main(python_files)),
        (
            "dead code",
            "\n=== DEAD CODE ===",
            lambda: dead_code.scoped(dead_code_targets(changed), data_changed=data_changed),
        ),
        # the section runs the scan with no argv: the gate's own flags are not jscpd's
        ("duplicates", "\n=== DUPLICATE BLOCKS ===", lambda: jscpd_report.main([])),
        # a benchmark that measures time without the shared contract must say why in one place. This
        #   runs in the gate so a new one cannot land unreviewed and surface on an unrelated push
        ("timing contract", "\n=== BENCHMARK TIMING CONTRACT ===", timing_contract_check),
        ("dynamic imports", "\n=== DYNAMIC IMPORTS ===", lambda: dynamic_imports.main(python_files)),
        ("walrus", "\n=== WALRUS OPERATOR ===", lambda: walrus.main(python_files)),
        ("expression", "\n=== EXPRESSION DEPTH ===", lambda: expression.main(python_files)),
        ("nested calls", "\n=== NESTED CALLS ===", lambda: nested_calls.main(python_files)),
        ("spelling variants", "\n=== AMERICAN SPELLING ===", lambda: spellings.main(existing)),
        ("spelling", "\n=== SPELLING ===", lambda: spelling_check(existing)),
        ("advisories", "", advisory_check),
        ("lock check", "\n=== DEPENDENCY HYGIENE ===", lock_check),
        ("deptry", "", declaration_check),
    )
    chosen = [Section(name, banner, function) for name, banner, function in table if name in selected]
    # one walk and one read per file for the whole run: twenty sections call the walkers otherwise
    with file_sets.cached():
        printed = run_and_report(chosen, _flag(argv, "--summary"))
    slowest = sorted(TIMES, key=lambda item: float(str(item["seconds"])), reverse=True)[:3]
    summary = ", ".join(f"{item['section']} {item['seconds']}s" for item in slowest)
    timings = write_timings()
    if any(item["status"] for item in TIMES):
        print(f"\n[TIME] {timings} (slowest: {summary})")
    return report_sections(printed)


def _prune_after_run() -> None:
    """Keep every regenerable tree two deep, so the log this run wrote never becomes a backlog."""
    # imported here because the pruners belong to the tools role, not to the gate

    for line in prune_generated(7, 30, 30, dry_run=False):
        print(f"[PRUNE] {line}")
    count, freed = cleanup.prune_outputs(dry_run=False)
    if count:
        print(f"[PRUNE] superseded run evidence: {count} item(s), {freed / 1e6:.1f} MB")
    expired = cleanup.prune_trash()
    if expired:
        print(f"[PRUNE] trash older than {cleanup.TRASH_DAYS} days: {expired} folder(s)")


def _package_summary() -> dict[str, int] | None:
    """Installed package counts, recorded as their own section beside the advisory audit."""
    started = time.perf_counter()
    counts = package_audit.summary()
    TIMES.append({"section": "package summary", "seconds": round(time.perf_counter() - started, 2), "status": 0})
    return counts


def _without_reused(sections: list[Section], reuse: set[str] | None) -> list[Section]:
    """Drop the sections a green commit-stage run already covered, naming them once."""
    if not reuse:
        return sections
    skipped = sorted(section.name for section in sections if section.name in reuse)
    if skipped:
        print(f"[GATE] reusing {len(skipped)} section(s) green at commit: {', '.join(skipped)}", flush=True)
    return [section for section in sections if section.name not in reuse]


def _by_gate(sections: list[Section], local: bool, every: bool, pushing: bool) -> list[Section]:
    """Content at commit, content plus environment at push, all machine checks for --local or --all."""
    if local:
        return [section for section in sections if section.name in LOCAL_SECTIONS]
    if every:
        return sections
    hidden = set() if pushing else ENV_SECTIONS
    return [section for section in sections if section.name not in hidden]


def full_gate(
    argv: list[str] | None = None,
    reuse: set[str] | None = None,
    pushing: bool = False,
    changed: list[str] | None = None,
) -> int:
    """Run every section. --all and an empty change set both land here.

    At push with a known change set, types, dead code and inventory scope to that range: types checks the
    changed modules and their direct importers and falls back to the whole project when the reach is wide,
    dead code skips files whose identifiers did not move, and inventory counts only files the range touched.
    The environment sections still run in full, because they judge the installed venv as it stands now and
    advisories must stay fresh. A manual --all or a range with no baseline keeps the whole-tree answers.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-format-check", action="store_true", help="skip the ruff format comparison")
    parser.add_argument("--summary", action="store_true", help="one line per section instead of the transcript")
    parser.add_argument("--prune", action="store_true", help="list installed packages nothing imports or declares")
    parser.add_argument("--remove", action="store_true", help="with --prune: uninstall those leftovers")
    parser.add_argument(
        "--all",
        action="store_true",
        help="run every section in both gates; without it the content gate runs only what changed",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="run only the machine-state and environment sections, which the git hooks leave out",
    )
    args = parser.parse_args(argv)
    if args.prune:
        return package_audit.main(remove=args.remove)

    counts = _package_summary() if (args.local or args.all or pushing) else {}
    # the push backstop scopes to the unpushed range when one is known. Everything else stays whole-tree
    scoped_push = pushing and bool(changed) and not args.all and not args.local
    python_changed = [path for path in (changed or []) if path.endswith(".py")]
    live_python = [path for path in python_changed if (project_cfg.BASE_DIR / path).is_file()]
    data_changed = any(Path(path).suffix.lower() in {".json", ".yaml", ".yml"} for path in (changed or []))
    types_run = (lambda: scoped_type_check(python_changed)) if scoped_push and python_changed else type_check
    dead_run = (
        (lambda: dead_code.scoped(dead_code_targets(changed or []), data_changed=data_changed))
        if scoped_push
        else (lambda: dead_code.main([]))
    )
    inventory_run = (
        (lambda: inventory_check(counts or {}, live_python)) if scoped_push else (lambda: inventory_check(counts or {}))
    )
    sections = [
        Section("layout", "=== LAYOUT ===", layout.main),
        Section("local state", "\n=== LOCAL STATE ===", local_state.main),
        Section("single-owner tokens", "\n=== SINGLE-OWNER TOKENS ===", lambda: owned_tokens.main([])),
        Section("docs", "\n=== DOCUMENTATION ===", lambda: docs.main([])),
        Section("model references", "\n=== MODEL REFERENCE DRIFT ===", model_references.main),
        Section("front-end wiring", "\n=== FRONT-END WIRING ===", frontend_wiring.main),
        Section("network timeouts", "\n=== NETWORK TIMEOUTS ===", lambda: network_timeouts.main([])),
        Section("overlay access", "\n=== OVERLAY ACCESS ===", lambda: overlay_access.main([])),
        Section("package markers", "\n=== PACKAGE MARKERS ===", lambda: package_markers.main([])),
        Section(
            "private data",
            "\n=== PRIVATE DATA ===",
            lambda: privacy_check([]),
            lambda status: print(
                "[OK] No overlay vocabulary or private address in tracked text"
                if not status
                else "[FAIL] Private data above"
            ),
        ),
        Section(
            "lint",
            "\n=== LINT ===",
            lint_check,
            lambda status: print("[OK] Lint clean" if not status else "[FAIL] Lint findings above"),
        ),
        Section("types", "", types_run),
        Section("inventory", "", inventory_run),
    ]
    if not args.no_format_check:
        sections.append(
            Section(
                "formatting",
                "\n=== PYTHON FORMATTING ===",
                format_check,
                lambda status: print(
                    "[OK] Formatting matches" if not status else "[FAIL] Formatting differs; run review/format_py.bat"
                ),
            )
        )
    lock: dict[str, list[str]] = {}

    def run_lock() -> int:
        """The lock issues, kept for the verdict lines that print after deptry."""
        lock["issues"] = package_audit.lock_issues()
        return int(bool(lock["issues"]))

    def report_lock(_status: int) -> None:
        if counts:
            print(f"{counts['locked']} locked, {counts['installed']} installed, {counts['leftovers']} leftovers")

    def report_declaration(status: int) -> None:
        print("[OK] Imports match the pins" if not status else "[FAIL] deptry reported issues")
        for issue in lock["issues"][:10]:
            print(f"[FAIL] {issue}")
        print("[OK] uv.lock matches pyproject" if not lock["issues"] else f"[FAIL] {len(lock['issues'])} lock issue(s)")

    sections.extend(
        [
            Section("typography", "\n=== TYPOGRAPHIC PUNCTUATION ===", lambda: typography.main([])),
            Section("semicolons", "\n=== PROSE SEMICOLONS ===", lambda: semicolons.main([])),
            Section("comments", "\n=== COMMENTS ===", lambda: comments.main([])),
            Section("annotations", "\n=== ANNOTATION COMPLEXITY ===", lambda: annotations.main([])),
            Section("line length", "\n=== LINE LENGTH ===", lambda: line_length.main([])),
            Section("bare any", "\n=== BARE ANY ===", lambda: bare_any.main([])),
            Section("dead code", "\n=== DEAD CODE ===", dead_run),
            Section("duplicates", "\n=== DUPLICATE BLOCKS ===", lambda: jscpd_report.main([])),
            Section("timing contract", "\n=== BENCHMARK TIMING CONTRACT ===", timing_contract_check),
            Section("dynamic imports", "\n=== DYNAMIC IMPORTS ===", lambda: dynamic_imports.main([])),
            Section("walrus", "\n=== WALRUS OPERATOR ===", lambda: walrus.main([])),
            Section("expression", "\n=== EXPRESSION DEPTH ===", lambda: expression.main([])),
            Section("nested calls", "\n=== NESTED CALLS ===", lambda: nested_calls.main([])),
            Section("output", "\n=== CONSOLE OUTPUT ===", lambda: output_lines.main([])),
            Section("hardcoded paths", "\n=== HARDCODED PATHS ===", lambda: hardcoded_paths.main([])),
            Section("taxonomy", "\n=== TAXONOMY OVERLAP ===", lambda: taxonomies.main([])),
            Section("spelling variants", "\n=== AMERICAN SPELLING ===", lambda: spellings.main([])),
            Section(
                "spelling",
                "\n=== SPELLING ===",
                spelling_check,
                lambda status: print("[OK] Spelling clean" if not status else "[FAIL] Spelling findings above"),
            ),
            Section("advisories", "", advisory_check),
            Section("lock check", "\n=== DEPENDENCY HYGIENE ===", run_lock, report_lock),
            Section("deptry", "", declaration_check, report_declaration),
        ]
    )
    sections = _by_gate(sections, args.local, args.all, pushing)
    printed = run_and_report(_without_reused(sections, reuse), args.summary)

    slowest = sorted(TIMES, key=lambda item: float(str(item["seconds"])), reverse=True)[:3]
    summary = ", ".join(f"{item['section']} {item['seconds']}s" for item in slowest)
    timings = write_timings()
    if any(item["status"] for item in TIMES):
        print(f"\n[TIME] {timings} (slowest: {summary})")
    if args.local or args.all:
        _prune_after_run()
    return report_sections(printed)


def main(argv: list[str] | None = None) -> int:
    """Scope the gate to the change by default. `--all`, `--prune` or a clean tree run every section.

    `--commit` is the pre-commit stage, which judges what it is about to record: the index against `HEAD`,
    so an unstaged edit cannot widen the set and earlier unpushed commits do not run again. `--push` is the
    pre-push stage: every section when the unpushed commits touch Python, and only the prose sections when
    they do not, since no Python behavior changed and the last push was green.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    # a run's status comes from its own sections, so no earlier run in this process can fail it
    global _started_at, _stage, _checked
    TIMES.clear()
    _started_at = time.perf_counter()
    pushing = _flag(argv, "--push")
    committing = _flag(argv, "--commit")
    local = _flag(argv, "--local")
    _stage = "local" if local else ("push" if pushing else ("commit" if committing else "manual"))
    argv = [argument for argument in argv if argument not in ("--push", "--commit")]
    # the local gate judges this machine, not the change set, so git has nothing to say about it
    if local:
        return full_gate(argv)
    baseline = True
    try:
        changed = staged_since_head() if committing else changed_since_upstream()
    except GitError as error:
        print(f"[FAIL] git could not report the change: {error}")
        return 1
    except NoUpstreamError:
        # Nothing to compare against, so no section can be narrowed on evidence. Every one runs.
        baseline = False
        changed = []
        print("[GATE] this branch has no upstream ref; every section runs", flush=True)
    # a clean tree is evidence that nothing needs checking, unless a flag asked for the whole gate
    _checked = sorted(set(changed))
    forced = _flag(argv, "--all") or _flag(argv, "--prune")
    if not changed and not forced:
        if baseline:
            print("[GATE] nothing is uncommitted or unpushed; nothing to check, and --all runs every section")
            return 0
        return full_gate(argv, pushing=pushing)
    prose_only = pushing and not any(path.endswith(".py") for path in changed)
    if prose_only:
        print("[PUSH] no Python change since upstream; prose sections only", flush=True)
    reuse = committed_sections(changed) if pushing else None
    if prose_only or (not pushing and not forced and changed):
        return touched_gate(argv, changed, pushing=pushing, reuse=reuse)
    return full_gate(argv, reuse=reuse, pushing=pushing, changed=changed if baseline else None)


if __name__ == "__main__":
    if consent.full_run_refused("scripts.review", sys.argv[1:]):
        print(
            "[REFUSE] the content gate runs at commit (--commit, pre-commit hook) and at push "
            f"(--push, pre-push hook); {consent.FLAG} is not a bypass for this entry point. Run the local gate "
            "with --local, both gates with --all, or commit for the scoped run when iterating.",
            flush=True,
        )
        raise SystemExit(2)
    raise SystemExit(main())
