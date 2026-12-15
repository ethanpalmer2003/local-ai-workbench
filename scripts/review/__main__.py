"""Run the repository structure, type and size/complexity reviews.

installed trees, weights, trash and run evidence hold no prose the spelling check owns

basedpyright threads on the whole project: six measured fastest on this 12-core box at 7.7 s whole-project,
  against 12.3 s at two threads measured 2026-12-09

wall clock from the first section to the last, since concurrent sections sum to more than the wait

which stage wrote this run: a section costs more over every unpushed change than over one commit

the paths this run judged, recorded so the push stage can reuse a green commit run for the same set

sections that share nothing and mostly wait rather than compute, so they run together and print in order
"""

import argparse
import contextlib
import io
import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple, TextIO

from scripts.config import project_config as project_cfg
from scripts.config import trash
from scripts.review import ai_workspace, output_lines
from scripts.review.audit import package_audit, package_markers, yaml_style
from scripts.review.checks import (
    annotations,
    bare_any,
    comments,
    dead_code,
    dynamic_imports,
    expression,
    json_boundaries,
    line_length,
    nested_calls,
    network_timeouts,
    semicolons,
    spellings,
    technical_writing,
    type_casts,
    typescript,
    typography,
    unslop,
    walrus,
)
from scripts.review.config import REVIEW
from scripts.review.registries import jscpd_report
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
from scripts.shared.section_output import (
    actionable_lines,
    emit_findings,
    emit_section,
    skipped,
    slow_sections,
    verdict_line,
)
from scripts.tools import push_schedule
from scripts.tools.maintenance import cleanup
from scripts.tools.maintenance.state_cleanup import prune_generated

SPELL_EXCLUDED = tuple(
    f"{path.relative_to(project_cfg.BASE_DIR).as_posix()}/"
    for path in (project_cfg.DATA_DIR, project_cfg.FRAMEWORKS_DIR, trash.trash_root(), *project_cfg.EVIDENCE_DIRS)
)
TIMES: list[dict[str, Any]] = []
TYPE_THREADS = 6
_started_at = 0.0
_stage = "manual"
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
    """Codespell over the change at edit time and the whole tree at push.

    the same suffix vocabulary as the text checks: an imported patch keeps the upstream spelling

    captured: --count prints one bare total per batch, which is noise on a clean run
    """
    checker = project_cfg.VENV_BIN_DIR / project_cfg.exe_name("codespell")
    targets = [path for path in paths if file_sets.is_text(path)] if paths else _spelling_targets()
    status = 0
    for start in range(0, len(targets), 80):
        result = subprocess.run(
            [str(checker), "--ignore-words=.codespell-ignore.txt", "--count", *targets[start : start + 80]],
            cwd=project_cfg.BASE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        print_on_failure(result)
        status |= result.returncode
    return status


def security_audit() -> tuple[int, str]:
    """Advisory count for the installed environment. An unreachable feed is a warning, not a defect."""
    checker = project_cfg.VENV_BIN_DIR / project_cfg.exe_name("pip-audit")
    result = subprocess.run(
        [str(checker), "--local", "--progress-spinner", "off", "--format", "json"],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        report = json.loads(result.stdout)
        if not isinstance(report, dict):
            raise ValueError("Expected a JSON object")
    except json.JSONDecodeError:
        return 0, "[WARN] Advisory feed unreachable; nothing was checked"
    findings = sum(len(dep.get("vulns") or []) for dep in report.get("dependencies", []))
    if not findings:
        return 0, "[OK] No known advisories"
    return 1, f"[FAIL] {findings} known advisor{'y' if findings == 1 else 'ies'} in the installed environment"


def declaration_check() -> int:
    """deptry: every import is covered by a declared dependency, and no declaration is unused."""
    return package_audit.declaration_check()


def lock_check() -> int:
    """The lock issues, printed where they are found, so one status reaches the timing log."""
    return package_audit.lock_check()


def lint_check(paths: list[str] | None = None) -> int:
    """ruff lint: the configured rule set, including the McCabe limit."""
    checker = project_cfg.VENV_BIN_DIR / project_cfg.exe_name("ruff")
    result = subprocess.run(
        [str(checker), "check", "--config", str(project_cfg.BASE_DIR / "pyproject.toml"), *(paths or ["."])],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    print_on_failure(result)
    return result.returncode


def format_check(paths: list[str] | None = None) -> int:
    """ruff format --check over the tree, or over the change when the edit level passes paths."""
    checker = project_cfg.VENV_BIN_DIR / project_cfg.exe_name("ruff")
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


def _basedpyright(targets: list[str]) -> int:
    """Run basedpyright captured, so its output lands in the section buffer for emit filtering."""
    checker = project_cfg.VENV_BIN_DIR / project_cfg.exe_name("basedpyright")
    try:
        result = subprocess.run(
            [str(checker), "--level", "error", "--threads", str(TYPE_THREADS), *targets],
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
    print(result.stdout, end="", flush=True)
    print(result.stderr, end="", flush=True)
    return result.returncode


def type_check() -> int:
    """basedpyright over the whole project. The slowest section, so it runs at push only."""
    print("\n=== TYPE CHECK ===", flush=True)
    return _basedpyright([])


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
    targets = module_paths(reachable)
    print(f"[SCOPE] types: {len(targets)}/{len(known)} modules (change + importers)")
    return _basedpyright(targets)


def inventory_check(counts: dict[str, int], paths: list[str] | None = None) -> int:
    """Folder and function inventory. It writes a report, so it runs at push only."""
    print("\n=== REPOSITORY INVENTORY ===", flush=True)
    return ai_workspace.inventory(counts, paths)


def privacy_check(paths: list[str]) -> int:
    """The overlay privacy scan, owned by the AI workspace profile."""
    return ai_workspace.privacy_check(paths)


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

    - a broken section must not take the whole gate down with it
    """
    started = time.perf_counter()
    try:
        status = function(*args)
    except Exception as error:
        print(f"[FAIL] {name} raised {type(error).__name__}: {error}")
        status = 1
    TIMES.append({"section": name, "seconds": round(time.perf_counter() - started, 2), "status": status})
    return status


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
    """Run one concurrent section with its output captured, recording its duration and status.

    - a section that raises is a failed section, not a lost thread
    """
    started = time.perf_counter()
    try:
        with stream.collecting() as buffer:
            status = function()
    except Exception as error:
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
            emit_section(section.banner, status, output)
    return printed


def print_summary(printed: dict[str, str]) -> None:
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


def run_and_report(sections: list[Section], summary: bool) -> dict[str, str]:
    """Run the sections and, when the run asked for it, print the one-line-per-section view."""
    printed = run_sections(sections, quiet=summary)
    if summary:
        print_summary(printed)
    return printed


def write_timings() -> Path:
    """One file per gate run under the prunable logs folder. A run's own sections sit inside it.

    a rewritten history has no upstream to compare against yet, and that is not a failed run
    """
    folder = project_cfg.REVIEW_LOGS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{time.time_ns()}.json"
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


def _report_timings() -> None:
    slowest = sorted(TIMES, key=lambda item: float(str(item["seconds"])), reverse=True)[:3]
    summary = ", ".join(f"{item['section']} {item['seconds']}s" for item in slowest)
    timings = write_timings()
    if any(item["status"] for item in TIMES):
        print(f"\n[TIME] {timings} (slowest: {summary})")


def touched_gate(
    argv: list[str] | None = None,
    changed: list[str] | None = None,
    pushing: bool = False,
    reuse: set[str] | None = None,
) -> int:
    """Run only the sections the change reaches, cheapest first.

    At the commit stage the push-only sections are dropped, so a local commit stays cheap. The push
    stage runs every section and is where a type error, an over-cap file or a dead definition lands.

    a rename leaves the old name in the change set, and a deleted file has nothing to read

    the orphan half reads the tracked file list, so it is worth running only when data moved

    the section runs the scan with no argv: the gate's own flags are not jscpd's

    a benchmark that measures time without the shared contract must say why in one place. This
      runs in the gate so a new one cannot land unreviewed and surface on an unrelated push

    one walk and one read per file for the whole run: twenty sections call the walkers otherwise
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    changed = changed_since_upstream() if changed is None else changed
    existing = [path for path in changed if (project_cfg.BASE_DIR / path).is_file()]
    python_files = [path for path in existing if path.endswith(".py")]
    data_changed = any(Path(path).suffix.lower() in {".json", ".yaml", ".yml"} for path in changed)
    selected = touched_sections(changed)
    selected |= ENV_SECTIONS if pushing else {"local state"}
    selected = {name for name in selected if REVIEW.section_enabled(name)}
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
        ("layout", "=== LAYOUT ===", lambda: ai_workspace.layout_scoped(changed)),
        ("local state", "\n=== LOCAL STATE ===", ai_workspace.local_state_main),
        ("single-owner tokens", "\n=== SINGLE-OWNER TOKENS ===", lambda: ai_workspace.owned_tokens_main(existing)),
        ("docs", "\n=== DOCUMENTATION ===", ai_workspace.docs_main),
        ("model references", "\n=== MODEL REFERENCE DRIFT ===", ai_workspace.model_references_main),
        ("front-end wiring", "\n=== FRONT-END WIRING ===", ai_workspace.frontend_wiring_main),
        ("network timeouts", "\n=== NETWORK TIMEOUTS ===", lambda: network_timeouts.main(python_files)),
        (
            "overlay",
            "\n=== OVERLAY ===",
            lambda: ai_workspace.overlay_access_main(ai_workspace.overlay_targets(python_files, existing)),
        ),
        ("package markers", "\n=== PACKAGE MARKERS ===", lambda: package_markers.main([])),
        ("private data", "\n=== PRIVATE DATA ===", lambda: privacy_check(existing)),
        ("lint", "\n=== LINT ===", lambda: lint_check(python_files)),
        ("types", "", lambda: scoped_type_check(existing)),
        ("formatting", "\n=== PYTHON FORMATTING ===", lambda: format_check(python_files)),
        ("inventory", "", lambda: inventory_check({}, python_files)),
        ("typography", "\n=== TYPOGRAPHIC PUNCTUATION ===", lambda: typography.main(existing)),
        ("yaml style", "\n=== YAML STYLE ===", lambda: yaml_style.main(existing)),
        ("semicolons", "\n=== PROSE SEMICOLONS ===", lambda: semicolons.main(existing)),
        ("unslop", "\n=== UNSLOP ===", lambda: unslop.main(existing)),
        ("technical writing", "\n=== TECHNICAL WRITING ===", lambda: technical_writing.main(existing)),
        ("import floors", "\n=== IMPORT FLOORS ===", ai_workspace.import_floors_main),
        ("comments", "\n=== COMMENTS ===", lambda: comments.main(python_files)),
        ("annotations", "\n=== ANNOTATION COMPLEXITY ===", lambda: annotations.main(python_files)),
        ("line length", "\n=== LINE LENGTH ===", lambda: line_length.main(python_files)),
        ("bare any", "\n=== BARE ANY ===", lambda: bare_any.main(python_files)),
        ("type casts", "\n=== TYPE CASTS ===", lambda: type_casts.main(python_files)),
        ("json boundaries", "\n=== JSON BOUNDARIES ===", lambda: json_boundaries.main(python_files)),
        ("typescript", "\n=== TYPESCRIPT ===", typescript.main),
        (
            "dead code",
            "\n=== DEAD CODE ===",
            lambda: dead_code.scoped(dead_code_targets(changed), data_changed=data_changed),
        ),
        ("duplicates", "\n=== DUPLICATE BLOCKS ===", lambda: jscpd_report.main([])),
        ("timing contract", "\n=== BENCHMARK TIMING CONTRACT ===", ai_workspace.timing_contract),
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
    with file_sets.cached():
        printed = run_and_report(chosen, _flag(argv, "--summary"))
    _report_timings()
    return report_sections(printed)


def _prune_after_run() -> None:
    """Keep every regenerable tree two deep, so the log this run wrote never becomes a backlog.

    imported here because the pruners belong to the tools role, not to the gate
    """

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

    At push with a known change set, types, dead code, inventory and private data scope to that range.
    Unchanged files keep their commit-stage verdict. A manual --all keeps the whole-tree answers.

    the push backstop scopes to the unpushed range when one is known. Everything else stays whole-tree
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
    scoped_push = pushing and bool(changed) and not args.all and not args.local
    python_changed = [path for path in (changed or []) if path.endswith(".py")]
    live_python = [path for path in python_changed if (project_cfg.BASE_DIR / path).is_file()]
    live_changed = [path for path in (changed or []) if (project_cfg.BASE_DIR / path).is_file()]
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
    private_run = (
        (lambda: privacy_check(live_changed) if live_changed else 0) if scoped_push else (lambda: privacy_check([]))
    )
    sections = [
        Section("layout", "=== LAYOUT ===", ai_workspace.layout_main),
        Section("local state", "\n=== LOCAL STATE ===", ai_workspace.local_state_main),
        Section("single-owner tokens", "\n=== SINGLE-OWNER TOKENS ===", lambda: ai_workspace.owned_tokens_main([])),
        Section("docs", "\n=== DOCUMENTATION ===", ai_workspace.docs_main),
        Section("model references", "\n=== MODEL REFERENCE DRIFT ===", ai_workspace.model_references_main),
        Section("front-end wiring", "\n=== FRONT-END WIRING ===", ai_workspace.frontend_wiring_main),
        Section("network timeouts", "\n=== NETWORK TIMEOUTS ===", lambda: network_timeouts.main([])),
        Section("overlay access", "\n=== OVERLAY ACCESS ===", ai_workspace.overlay_access_main),
        Section("package markers", "\n=== PACKAGE MARKERS ===", lambda: package_markers.main([])),
        Section(
            "private data",
            "\n=== PRIVATE DATA ===",
            private_run,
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
            print(f"[INFO] {counts['locked']} locked, {counts['installed']} installed, {counts['leftovers']} leftovers")

    def report_declaration(status: int) -> None:
        print("[OK] Imports match the pins" if not status else "[FAIL] deptry reported issues")
        emit_findings(lock["issues"][:10])
        print("[OK] uv.lock matches pyproject" if not lock["issues"] else f"[FAIL] {len(lock['issues'])} lock issue(s)")

    sections.extend(
        [
            Section("typography", "\n=== TYPOGRAPHIC PUNCTUATION ===", lambda: typography.main([])),
            Section("yaml style", "\n=== YAML STYLE ===", lambda: yaml_style.main([])),
            Section("semicolons", "\n=== PROSE SEMICOLONS ===", lambda: semicolons.main([])),
            Section("unslop", "\n=== UNSLOP ===", lambda: unslop.main([])),
            Section("technical writing", "\n=== TECHNICAL WRITING ===", lambda: technical_writing.main([])),
            Section("import floors", "\n=== IMPORT FLOORS ===", ai_workspace.import_floors_main),
            Section("comments", "\n=== COMMENTS ===", lambda: comments.main([])),
            Section("annotations", "\n=== ANNOTATION COMPLEXITY ===", lambda: annotations.main([])),
            Section("line length", "\n=== LINE LENGTH ===", lambda: line_length.main([])),
            Section("bare any", "\n=== BARE ANY ===", lambda: bare_any.main([])),
            Section("type casts", "\n=== TYPE CASTS ===", lambda: type_casts.main([])),
            Section("json boundaries", "\n=== JSON BOUNDARIES ===", lambda: json_boundaries.main([])),
            Section("typescript", "\n=== TYPESCRIPT ===", typescript.main),
            Section("dead code", "\n=== DEAD CODE ===", dead_run),
            Section("duplicates", "\n=== DUPLICATE BLOCKS ===", lambda: jscpd_report.main([])),
            Section("timing contract", "\n=== BENCHMARK TIMING CONTRACT ===", ai_workspace.timing_contract),
            Section("dynamic imports", "\n=== DYNAMIC IMPORTS ===", lambda: dynamic_imports.main([])),
            Section("walrus", "\n=== WALRUS OPERATOR ===", lambda: walrus.main([])),
            Section("expression", "\n=== EXPRESSION DEPTH ===", lambda: expression.main([])),
            Section("nested calls", "\n=== NESTED CALLS ===", lambda: nested_calls.main([])),
            Section("output", "\n=== CONSOLE OUTPUT ===", lambda: output_lines.main([])),
            Section("hardcoded paths", "\n=== HARDCODED PATHS ===", ai_workspace.hardcoded_paths_main),
            Section("taxonomy", "\n=== TAXONOMY OVERLAP ===", ai_workspace.taxonomies_main),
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
    sections = [section for section in sections if REVIEW.section_enabled(section.name)]
    sections = _by_gate(sections, args.local, args.all, pushing)
    printed = run_and_report(_without_reused(sections, reuse), args.summary)
    _report_timings()
    if args.local or args.all or pushing:
        _prune_after_run()
    return report_sections(printed)


def main(argv: list[str] | None = None) -> int:
    """Scope the gate to the change by default. `--all`, `--prune` or a clean tree run every section.

    `--commit` is the pre-commit stage, which judges what it is about to record: the index against `HEAD`,
    so an unstaged edit cannot widen the set and earlier unpushed commits do not run again. `--push` is the
    pre-push stage: every section when the unpushed commits touch Python, and only the prose sections when
    they do not, since no Python behavior changed and the last push was green.

    a run's status comes from its own sections, so no earlier run in this process can fail it

    the local gate judges this machine, not the change set, so git has nothing to say about it

    Nothing to compare against, so no section can be narrowed on evidence. Every one runs.

    a clean tree is evidence that nothing needs checking, unless a flag asked for the whole gate
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    global _started_at, _stage, _checked
    TIMES.clear()
    _started_at = time.perf_counter()
    pushing = _flag(argv, "--push")
    committing = _flag(argv, "--commit")
    local = _flag(argv, "--local")
    _stage = "local" if local else ("push" if pushing else ("commit" if committing else "manual"))
    argv = [argument for argument in argv if argument not in ("--push", "--commit")]
    if local:
        return full_gate(argv)
    if pushing and not _flag(argv, "--all") and not _flag(argv, "--prune"):
        if not push_schedule.hook_due("full review gate"):
            return 0
        _checked = []
        return full_gate(argv, pushing=True, changed=None)
    baseline = True
    try:
        changed = staged_since_head() if committing else changed_since_upstream()
    except GitError as error:
        print(f"[FAIL] git could not report the change: {error}")
        return 1
    except NoUpstreamError:
        baseline = False
        changed = []
        print("[GATE] this branch has no upstream ref; every section runs", flush=True)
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
