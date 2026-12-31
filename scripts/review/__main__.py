"""Run the repository structure, type and size/complexity reviews."""

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review import ai_workspace, environment_checks, output_lines
from scripts.review.audit import docstrings, option_sprawl, package_audit, package_markers
from scripts.review.audit.windows import yaml_style
from scripts.review.checks import dead_code, network_timeouts, per_file_fetches, skip_policy, version_pins
from scripts.review.checks.prose import prose_economy, spellings, technical_writing, typography, unslop
from scripts.review.checks.style import (
    annotations,
    bare_any,
    comments,
    dynamic_imports,
    expression,
    json_boundaries,
    line_length,
    nested_calls,
    semicolons,
    type_casts,
    walrus,
)
from scripts.review.checks.workbench import typescript
from scripts.review.core.config import REVIEW, ReviewConfig
from scripts.review.core.reuse import (
    ENV_SECTIONS,
    FAST_PERIODIC_SECTIONS,
    LOCAL_SECTIONS,
    PERIODIC_SECTIONS,
    PUSH_ONLY_SECTIONS,
    committed_sections,
    periodic_changes,
    retry_sections,
    touched_sections,
)
from scripts.review.core.sections import TIMES, Section, report_sections, run_and_report
from scripts.review.registries import jscpd_report
from scripts.shared import consent, file_sets
from scripts.shared.file_sets import GitError, NoUpstreamError, changed_since_upstream, staged_since_head
from scripts.shared.io.captured import print_on_failure
from scripts.shared.platform import terminal
from scripts.shared.section_output import emit_capped
from scripts.tools import push_schedule
from scripts.tools.maintenance import cleanup
from scripts.tools.maintenance.state_cleanup import prune_generated

TYPE_THREADS = 6
_started_at = 0.0
_stage = "manual"
_checked: list[str] = []


@dataclass(frozen=True)
class _GateContext:
    """One gate run's scope: changed paths, derived file sets and section options."""

    scoped: bool
    scoped_push: bool
    changed: list[str]
    existing: list[str]
    python_files: list[str]
    changed_python: list[str]
    data_changed: bool
    counts: dict[str, int]
    no_format_check: bool


def _lint_check(paths: list[str] | None = None) -> int:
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


def _format_check(paths: list[str] | None = None) -> int:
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


def _basedpyright(targets: list[str], *, runner: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> int:
    """Run basedpyright captured, so its output lands in the section buffer for emit filtering."""
    checker = project_cfg.VENV_BIN_DIR / project_cfg.exe_name("basedpyright")
    execute = subprocess.run if runner is None else runner
    try:
        result = execute(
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


def _type_check() -> int:
    """basedpyright over the whole project. The slowest section, so it runs at push only."""
    print("\n=== TYPE CHECK ===", flush=True)
    return _basedpyright([])


@dataclass(frozen=True)
class TypeSeams:
    """Optional checker provider for scoped type checking."""

    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None


@dataclass(frozen=True)
class GateSeams:
    """Optional git, timing and section collaborators for one gate run."""

    changed_since_upstream: Callable[[], list[str]] | None = None
    run_and_report: Callable[..., dict[str, str] | None] | None = None
    report_sections: Callable[..., int] | None = None
    write_timings: Callable[[], Path] | None = None
    package_summary: Callable[[], dict[str, int] | None] | None = None
    prune: Callable[[], None] | None = None
    scoped_type_check: Callable[[list[str]], int] | None = None
    type_check: Callable[[], int] | None = None
    dead_code_scoped: Callable[..., int] | None = None
    dead_code_main: Callable[..., int] | None = None
    inventory_check: Callable[..., int] | None = None
    privacy_check: Callable[[list[str]], int] | None = None


def _scoped_type_check(paths: list[str], *, seams: TypeSeams | None = None) -> int:
    """basedpyright on the changed non-test modules only.

    Importers and tests wait for the periodic full push, which checks the whole tree.
    """
    active = TypeSeams() if seams is None else seams
    print("\n=== TYPE CHECK ===", flush=True)
    targets = []
    for path in paths:
        relative = Path(path).as_posix()
        if (
            relative.endswith(".py")
            and relative.startswith("scripts/")
            and not relative.startswith("scripts/tests/")
            and Path(relative).is_file()
        ):
            targets.append(relative)
    if not targets:
        return 0
    print(f"[SCOPE] types: {len(targets)} changed module(s)")
    return _basedpyright(targets, runner=active.runner)


def _inventory_check(counts: dict[str, int], paths: list[str] | None = None) -> int:
    """Folder and function inventory. It writes a report, so it runs at push only."""
    print("\n=== REPOSITORY INVENTORY ===", flush=True)
    return ai_workspace.inventory(counts, paths)


def _privacy_check(paths: list[str], *, audit: Callable[[list[str]], int] | None = None) -> int:
    """The overlay privacy scan, owned by the AI workspace profile."""
    scanner = ai_workspace.privacy_check if audit is None else audit
    return scanner(paths)


def _write_timings() -> Path:
    """One file per gate run under the prunable logs folder. A run's own sections sit inside it.

    a rewritten history has no upstream to compare against
    yet, and that is not a failed run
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


def _dead_code_targets(changed: list[str]) -> list[str]:
    """The dead-code verdict reads the change set with deletions kept.

    Every other code check reads a file that still exists, so a deleted path gives it nothing. The
    dead-code verdict is the opposite: deleting a module is how a definition in a surviving file
    loses its last reader. The scan may be skipped only if every given path still has its upstream
    names, which a deleted path never does.
    """
    return [path for path in changed if path.endswith(".py")]


def _flag(argv: list[str], name: str) -> bool:
    return name in argv


def _layout_run(context: _GateContext) -> int:
    return ai_workspace.layout_scoped(context.changed) if context.scoped else ai_workspace.layout_main()


def _owned_tokens_run(context: _GateContext) -> int:
    return ai_workspace.owned_tokens_main(context.existing if context.scoped else [])


def _network_timeouts_run(context: _GateContext) -> int:
    return network_timeouts.main(context.python_files if context.scoped else [])


def _per_file_fetches_run(context: _GateContext) -> int:
    return per_file_fetches.main(context.python_files if context.scoped else [])


def _overlay_run(context: _GateContext) -> int:
    paths = ai_workspace.overlay_targets(context.python_files, context.existing) if context.scoped else []
    return ai_workspace.overlay_access_main(paths)


def _private_run(context: _GateContext, seams: GateSeams | None = None) -> int:
    active = GateSeams() if seams is None else seams
    scanner = _privacy_check if active.privacy_check is None else active.privacy_check
    if context.scoped:
        return scanner(context.existing)
    if context.scoped_push:
        return scanner(context.existing) if context.existing else 0
    return scanner([])


def _lint_run(context: _GateContext) -> int:
    return _lint_check(context.python_files) if context.scoped else _lint_check()


def _types_run(context: _GateContext, seams: GateSeams | None = None) -> int:
    active = GateSeams() if seams is None else seams
    scoped = _scoped_type_check if active.scoped_type_check is None else active.scoped_type_check
    full = _type_check if active.type_check is None else active.type_check
    if context.scoped:
        return scoped(context.existing)
    if context.scoped_push:
        return scoped(context.changed_python)
    return full()


def _format_run(context: _GateContext) -> int:
    if context.scoped:
        python_status = _format_check(context.python_files) if context.python_files else 0
    else:
        python_status = _format_check()
    bun_status = typescript.bun_format_check(context.existing if context.scoped else None)
    return python_status or bun_status


def _cohesion_run(context: _GateContext) -> int:
    return ai_workspace.cohesion_main(context.existing if context.scoped else None)


def _taxonomies_run(context: _GateContext) -> int:
    return ai_workspace.taxonomies_main(context.existing if context.scoped else None)


def _hardcoded_paths_run(context: _GateContext) -> int:
    return ai_workspace.hardcoded_paths_main(context.existing if context.scoped else None)


def _inventory_run(context: _GateContext, seams: GateSeams | None = None) -> int:
    active = GateSeams() if seams is None else seams
    counter = _inventory_check if active.inventory_check is None else active.inventory_check
    if context.scoped:
        return counter({}, context.python_files)
    if context.scoped_push:
        return counter(context.counts or {}, context.python_files)
    return counter(context.counts or {})


def _dead_code_run(context: _GateContext, seams: GateSeams | None = None) -> int:
    active = GateSeams() if seams is None else seams
    scoped = dead_code.scoped if active.dead_code_scoped is None else active.dead_code_scoped
    full = dead_code.main if active.dead_code_main is None else active.dead_code_main
    if context.scoped or context.scoped_push:
        return scoped(_dead_code_targets(context.changed), data_changed=context.data_changed)
    return full([])


def _spelling_run(context: _GateContext) -> int:
    return environment_checks.spell_check(context.existing if context.scoped else [])


def _early_sections(context: _GateContext, seams: GateSeams | None = None) -> list[Section]:
    from scripts.review.registries import exceptions as audit_exceptions

    sections = [
        Section("layout", "=== LAYOUT ===", lambda: _layout_run(context)),
        Section("local state", "\n=== LOCAL STATE ===", ai_workspace.local_state_main),
        Section("mirror audit", "\n=== MIRROR AUDIT ===", ai_workspace.mirror_main),
        Section("cohesion", "\n=== COHESION ===", lambda: _cohesion_run(context)),
        Section("one way", "\n=== ONE WAY PER JOB ===", ai_workspace.one_way_main),
        Section("single-owner tokens", "\n=== SINGLE-OWNER TOKENS ===", lambda: _owned_tokens_run(context)),
        Section("audit exceptions", "\n=== AUDIT EXCEPTIONS ===", audit_exceptions.check_main),
        Section("option sprawl", "\n=== OPTION SPRAWL ===", option_sprawl.main),
        Section("visibility", "\n=== VISIBILITY ===", ai_workspace.visibility_main),
        Section("docs", "\n=== DOCUMENTATION ===", ai_workspace.docs_main),
        Section("platform boundaries", "\n=== PLATFORM BOUNDARIES ===", ai_workspace.platform_boundaries_main),
        Section("model references", "\n=== MODEL REFERENCE DRIFT ===", ai_workspace.model_references_main),
        Section("model sync", "\n=== MODEL SYNC ===", ai_workspace.model_sync_main),
        Section("front-end wiring", "\n=== FRONT-END WIRING ===", ai_workspace.frontend_wiring_main),
        Section("network timeouts", "\n=== NETWORK TIMEOUTS ===", lambda: _network_timeouts_run(context)),
        Section("per-file fetches", "\n=== PER-FILE FETCHES ===", lambda: _per_file_fetches_run(context)),
        Section("overlay access", "\n=== OVERLAY ACCESS ===", lambda: _overlay_run(context)),
        Section("package markers", "\n=== PACKAGE MARKERS ===", lambda: package_markers.main([])),
        Section(
            "private data",
            "\n=== PRIVATE DATA ===",
            lambda: _private_run(context, seams),
            lambda status: print(
                "[OK] No overlay vocabulary or private address in tracked text"
                if not status
                else "[FAIL] Private data above"
            ),
        ),
        Section(
            "lint",
            "\n=== LINT ===",
            lambda: _lint_run(context),
            lambda status: print("[OK] Lint clean" if not status else "[FAIL] Lint findings above"),
        ),
        Section("types", "", lambda: _types_run(context, seams)),
        Section("inventory", "", lambda: _inventory_run(context, seams)),
    ]
    if context.scoped or not context.no_format_check:
        sections.append(
            Section(
                "formatting",
                "\n=== PYTHON FORMATTING ===",
                lambda: _format_run(context),
                lambda status: print(
                    "[OK] Formatting matches"
                    if not status
                    else "[FAIL] Formatting differs; run bat/windows/checks/format_py.bat or bun fmt"
                ),
            )
        )
    return sections


def _late_sections(context: _GateContext, seams: GateSeams | None = None) -> list[Section]:
    lock: dict[str, list[str]] = {}

    def run_lock() -> int:
        """The lock issues, kept for the verdict lines that print after deptry."""
        lock["issues"] = package_audit.lock_issues()
        return int(bool(lock["issues"]))

    def report_lock(_status: int) -> None:
        if context.counts:
            print(
                f"[INFO] {context.counts['locked']} locked, {context.counts['installed']} installed, "
                f"{context.counts['leftovers']} leftovers"
            )

    def report_declaration(status: int) -> None:
        print("[OK] Imports match the pins" if not status else "[FAIL] deptry reported issues")
        emit_capped(lock["issues"], 10)
        print("[OK] uv.lock matches pyproject" if not lock["issues"] else f"[FAIL] {len(lock['issues'])} lock issue(s)")

    text_paths = context.existing if context.scoped else []
    python_paths = context.python_files if context.scoped else []
    return [
        Section("typography", "\n=== TYPOGRAPHIC PUNCTUATION ===", lambda: typography.main(text_paths)),
        Section("yaml style", "\n=== YAML STYLE ===", lambda: yaml_style.main(text_paths)),
        Section("semicolons", "\n=== PROSE SEMICOLONS ===", lambda: semicolons.main(text_paths)),
        Section("unslop", "\n=== UNSLOP ===", lambda: unslop.main(text_paths)),
        Section("technical writing", "\n=== TECHNICAL WRITING ===", lambda: technical_writing.main(text_paths)),
        Section("prose economy", "\n=== PROSE ECONOMY ===", lambda: prose_economy.main([])),
        Section("uncited numbers", "\n=== UNCITED NUMBERS ===", ai_workspace.uncited_numbers_main),
        Section("message durability", "\n=== MESSAGE DURABILITY ===", ai_workspace.message_durability_main),
        Section("version pins", "\n=== VERSION PINS ===", lambda: version_pins.main([])),
        Section("skip policy", "\n=== SKIP POLICY ===", lambda: skip_policy.main(python_paths)),
        Section("import floors", "\n=== IMPORT FLOORS ===", ai_workspace.import_floors_main),
        Section("general specific", "\n=== GENERAL-SPECIFIC AUDIT ===", ai_workspace.general_specific_audit_main),
        Section("specific regressions", "\n=== SPECIFIC REGRESSIONS ===", ai_workspace.specific_regressions_main),
        Section("comments", "\n=== COMMENTS ===", lambda: comments.main(python_paths)),
        Section("docstrings", "\n=== DOCSTRINGS ===", lambda: docstrings.main(python_paths)),
        Section("annotations", "\n=== ANNOTATION COMPLEXITY ===", lambda: annotations.main(python_paths)),
        Section("line length", "\n=== LINE LENGTH ===", lambda: line_length.main(python_paths)),
        Section("bare any", "\n=== BARE ANY ===", lambda: bare_any.main(python_paths)),
        Section("type casts", "\n=== TYPE CASTS ===", lambda: type_casts.main(python_paths)),
        Section("json boundaries", "\n=== JSON BOUNDARIES ===", lambda: json_boundaries.main(python_paths)),
        Section("typescript", "\n=== TYPESCRIPT ===", typescript.main),
        Section("dead code", "\n=== DEAD CODE ===", lambda: _dead_code_run(context, seams)),
        Section("duplicates", "\n=== DUPLICATE BLOCKS ===", lambda: jscpd_report.main([])),
        Section("model lookups", "\n=== MODEL LOOKUPS ===", ai_workspace.model_lookups_main),
        Section("test duplicates", "\n=== TEST DUPLICATES ===", ai_workspace.test_duplicates_main),
        Section("test coupling", "\n=== TEST COUPLING ===", ai_workspace.test_coupling_main),
        Section("timing contract", "\n=== BENCHMARK TIMING CONTRACT ===", ai_workspace.timing_contract),
        Section("dynamic imports", "\n=== DYNAMIC IMPORTS ===", lambda: dynamic_imports.main(python_paths)),
        Section("walrus", "\n=== WALRUS OPERATOR ===", lambda: walrus.main(python_paths)),
        Section("expression", "\n=== EXPRESSION DEPTH ===", lambda: expression.main(python_paths)),
        Section("nested calls", "\n=== NESTED CALLS ===", lambda: nested_calls.main(python_paths)),
        Section("output", "\n=== CONSOLE OUTPUT ===", lambda: output_lines.main([])),
        Section("hardcoded paths", "\n=== HARDCODED PATHS ===", lambda: _hardcoded_paths_run(context)),
        Section("taxonomy", "\n=== TAXONOMY OVERLAP ===", lambda: _taxonomies_run(context)),
        Section("spelling variants", "\n=== AMERICAN SPELLING ===", lambda: spellings.main(text_paths)),
        Section(
            "spelling",
            "\n=== SPELLING ===",
            lambda: _spelling_run(context),
            lambda status: print("[OK] Spelling clean" if not status else "[FAIL] Spelling findings above"),
        ),
        Section("advisories", "", environment_checks.advisory_check),
        Section("lock check", "\n=== DEPENDENCY HYGIENE ===", run_lock, report_lock),
        Section("deptry", "", environment_checks.declaration_check, report_declaration),
    ]


def _all_sections(context: _GateContext, seams: GateSeams | None = None) -> list[Section]:
    return [*_early_sections(context, seams), *_late_sections(context, seams)]


def _report_timings(writer: Callable[[], Path] | None = None) -> None:
    slowest = sorted(TIMES, key=lambda item: float(str(item["seconds"])), reverse=True)[:3]
    summary = ", ".join(f"{item['section']} {item['seconds']}s" for item in slowest)
    timings = (_write_timings if writer is None else writer)()
    if any(item["status"] for item in TIMES):
        print(f"\n[TIME] {timings} (slowest: {summary})")


def _touched_gate(
    argv: list[str] | None = None,
    changed: list[str] | None = None,
    pushing: bool = False,
    reuse: set[str] | None = None,
    *,
    seams: GateSeams | None = None,
) -> int:
    """Run only the sections the change reaches, cheapest first."""
    active = GateSeams() if seams is None else seams
    argv = list(sys.argv[1:] if argv is None else argv)
    if changed is None:
        read_changes = (
            changed_since_upstream if active.changed_since_upstream is None else active.changed_since_upstream
        )
        changed = read_changes()
    existing = [path for path in changed if (project_cfg.BASE_DIR / path).is_file()]
    python_files = [path for path in existing if path.endswith(".py")]
    data_changed = any(Path(path).suffix.lower() in {".json", ".yaml", ".yml"} for path in changed)
    touched = touched_sections(changed)
    periodic = touched & PERIODIC_SECTIONS
    selected = touched - PERIODIC_SECTIONS
    if pushing:
        selected |= ENV_SECTIONS - PERIODIC_SECTIONS
    selected = {name for name in selected if REVIEW.section_enabled(name)}
    reused = set(reuse or ())
    if reused:
        print(f"[GATE] reusing {len(reused)} section(s) green at commit: {', '.join(sorted(reused))}", flush=True)
        selected -= reused
    deferred = selected & PUSH_ONLY_SECTIONS
    if not pushing:
        selected -= PUSH_ONLY_SECTIONS
    print(f"=== TOUCHED: {', '.join(sorted(selected))} ===", flush=True)
    if periodic:
        print(f"[PERIODIC] full push only: {', '.join(sorted(periodic))}", flush=True)
    if deferred and not pushing:
        print(f"[DEFER] to push: {', '.join(sorted(deferred))}", flush=True)
    context = _GateContext(
        scoped=True,
        scoped_push=False,
        changed=changed,
        existing=existing,
        python_files=python_files,
        changed_python=python_files,
        data_changed=data_changed,
        counts={},
        no_format_check=False,
    )
    chosen = [section for section in _all_sections(context, active) if section.name in selected]
    runner = run_and_report if active.run_and_report is None else active.run_and_report
    with file_sets.cached():
        printed = runner(chosen, _flag(argv, "--summary"), _flag(argv, "--verbose"))
    _report_timings(active.write_timings)
    reporter = report_sections if active.report_sections is None else active.report_sections
    return reporter(printed)


def _prune_after_run() -> None:
    """Keep every regenerable tree two deep, so the log this run wrote never becomes a backlog.

    imported here because the pruners belong to the
    tools role, not to the gate
    """

    for line in prune_generated(7, 30, 30, dry_run=False):
        print(f"[PRUNE] {line}")
    count, freed = cleanup.prune_outputs(dry_run=False)
    if count:
        print(f"[PRUNE] superseded run evidence: {count} item(s), {freed / 1e6:.1f} MB")
    expired = cleanup.prune_trash()
    if expired:
        print(f"[PRUNE] trash older than {cleanup.TRASH_DAYS} days: {expired} folder(s)")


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


ReportFn = Callable[..., dict[str, str] | None]


def _full_gate(
    argv: list[str] | None = None,
    reuse: set[str] | None = None,
    pushing: bool = False,
    changed: list[str] | None = None,
    *,
    periodic: bool = False,
    only_sections: frozenset[str] | None = None,
    report: ReportFn | None = None,
    package_summary: Callable[[], dict[str, int] | None] | None = None,
    prune: Callable[[], None] | None = None,
    timings: Callable[[], Path] | None = None,
    config: ReviewConfig | None = None,
    seams: GateSeams | None = None,
) -> int:
    """Run every section. --all and an empty change set both land here.

    At push with a known change set, types, dead code, inventory and private data scope to that range.
    Unchanged files keep their commit-stage verdict. A manual --all keeps the whole-tree answers.
    the push backstop scopes to the unpushed range when one is known. Everything else stays whole-tree
    """
    active = GateSeams() if seams is None else seams
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-format-check", action="store_true", help="skip the ruff format comparison")
    parser.add_argument("--summary", action="store_true", help="one line per section instead of the transcript")
    parser.add_argument("--verbose", action="store_true", help="print every section transcript, including passing ones")
    parser.add_argument("--prune", action="store_true", help="list installed packages nothing imports or declares")
    parser.add_argument("--remove", action="store_true", help="with --prune: uninstall those leftovers")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run every section in both gates. Without it the content gate runs only what changed.",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="run only the machine-state and environment sections, which the git hooks leave out",
    )
    args = parser.parse_args(argv)
    if args.prune:
        return package_audit.main(remove=args.remove)

    summary_reader = environment_checks.package_summary if package_summary is None else package_summary
    if package_summary is None and active.package_summary is not None:
        summary_reader = active.package_summary
    counts = summary_reader() if (args.local or args.all or pushing) else {}
    scoped_push = pushing and bool(changed) and not args.all and not args.local
    python_changed = [path for path in (changed or []) if path.endswith(".py")]
    live_python = [path for path in python_changed if (project_cfg.BASE_DIR / path).is_file()]
    live_changed = [path for path in (changed or []) if (project_cfg.BASE_DIR / path).is_file()]
    data_changed = any(Path(path).suffix.lower() in {".json", ".yaml", ".yml"} for path in (changed or []))
    context = _GateContext(
        scoped=False,
        scoped_push=scoped_push,
        changed=changed or [],
        existing=live_changed,
        python_files=live_python,
        changed_python=python_changed,
        data_changed=data_changed,
        counts=counts or {},
        no_format_check=args.no_format_check,
    )
    settings = REVIEW if config is None else config
    sections = [section for section in _all_sections(context, active) if settings.section_enabled(section.name)]
    if periodic and changed is not None:
        selected = touched_sections(changed)
        sections = [section for section in sections if section.name in selected]
        print(f"[PERIODIC] changed since last full: {len(changed)} path(s); {len(sections)} section(s)", flush=True)
    sections = _by_gate(sections, args.local, args.all, pushing)
    if only_sections is not None:
        sections = [section for section in sections if section.name in only_sections]
    reporter = run_and_report if report is None else report
    printed = reporter(_without_reused(sections, reuse), args.summary, args.verbose)
    timings_writer = active.write_timings if timings is None else timings
    _report_timings(timings_writer)
    if args.local or args.all or pushing:
        prune_fn = prune if prune is not None else active.prune
        (_prune_after_run if prune_fn is None else prune_fn)()
    verdict = report_sections if active.report_sections is None else active.report_sections
    return verdict(printed)


def _record_gate_result(result: int) -> int:
    failed = [str(item["section"]) for item in TIMES if item["status"]]
    if result and failed:
        push_schedule.record_gate_failure(failed)
    elif not result:
        push_schedule.clear_gate_failure()
    return result


def _push_periodic(
    argv: list[str] | None,
    pushing: bool,
    forced: bool,
    run_full: Callable[..., int],
    due: Callable[..., bool],
    fast_due: Callable[[], bool],
    read_last_full: Callable[[], str | None],
    gate_retry: Callable[[], frozenset[str]],
) -> tuple[bool, int]:
    global _checked
    if not pushing or forced:
        return False, 0
    retry = gate_retry()
    if retry:
        print(f"[PUSH] full review gate retry: {', '.join(sorted(retry))}", flush=True)
        _checked = []
        result = run_full(argv, pushing=True, only_sections=retry)
        return True, _record_gate_result(result)
    if due("full review gate"):
        _checked = []
        periodic_changed = periodic_changes(read_last_full)
        if periodic_changed is None:
            result = run_full(argv, pushing=True, changed=None)
        else:
            result = run_full(argv, pushing=True, changed=periodic_changed, periodic=True)
        return True, _record_gate_result(result)
    fast_result = _run_fast_periodic(argv, run_full, fast_due)
    return fast_result != 0, fast_result


def _run_fast_periodic(argv: list[str] | None, run_full: Callable[..., int], fast_due: Callable[[], bool]) -> int:
    """Run the fast periodic sections when due. Returns a failing status, or 0 to continue."""
    if not fast_due():
        return 0
    print(f"[INFO] Fast periodic sections due: {', '.join(FAST_PERIODIC_SECTIONS)}", flush=True)
    result = run_full(argv, pushing=True, changed=None, only_sections=FAST_PERIODIC_SECTIONS)
    if not result:
        push_schedule.complete_fast_run()
    return result


@dataclass(frozen=True)
class EntrySeams:
    changed: Callable[[], list[str]] | None = None
    staged: Callable[[], list[str]] | None = None
    full: Callable[..., int] | None = None
    touched: Callable[..., int] | None = None
    hook_due: Callable[..., bool] | None = None
    fast_due: Callable[[], bool] | None = None
    last_full_commit: Callable[[], str | None] | None = None
    committed: Callable[[list[str]], set[str]] | None = None
    retry: Callable[[list[str]], set[str]] | None = None
    gate_retry: Callable[[], frozenset[str]] | None = None
    suite: Callable[[], int] | None = None


def _gate_main(argv: list[str] | None = None, *, seams: EntrySeams | None = None) -> int:
    """Scope the gate to the change by default. `--all`, `--prune` or a clean tree run every section."""
    active = EntrySeams() if seams is None else seams
    read_changed = changed_since_upstream if active.changed is None else active.changed
    read_staged = staged_since_head if active.staged is None else active.staged
    run_full = _full_gate if active.full is None else active.full
    run_touched = _touched_gate if active.touched is None else active.touched
    due = push_schedule.hook_due if active.hook_due is None else active.hook_due
    fast_due = active.fast_due or (push_schedule.fast_due_now if active.hook_due is None else lambda: False)
    read_last_full = push_schedule.last_full_commit if active.last_full_commit is None else active.last_full_commit
    reuse_sections = committed_sections if active.committed is None else active.committed
    retry_reuse = retry_sections if active.retry is None else active.retry
    read_gate_retry = push_schedule.gate_retry_sections if active.gate_retry is None else active.gate_retry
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
        return run_full(argv)
    forced = _flag(argv, "--all") or _flag(argv, "--prune")
    handled, result = _push_periodic(argv, pushing, forced, run_full, due, fast_due, read_last_full, read_gate_retry)
    if handled:
        return result
    baseline = True
    try:
        changed = read_staged() if committing else read_changed()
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
        return run_full(argv, pushing=pushing)
    prose_only = pushing and not any(path.endswith(".py") for path in changed)
    if prose_only:
        print("[PUSH] no Python change since upstream; prose sections only", flush=True)
    reuse = reuse_sections(changed) if pushing else ((retry_reuse(changed) or None) if committing else None)
    if prose_only or not forced:
        return run_touched(argv, changed, pushing=pushing, reuse=reuse)
    return run_full(argv, reuse=reuse, pushing=pushing, changed=changed if baseline else None)


def main(argv: list[str] | None = None, *, seams: EntrySeams | None = None) -> int:
    """Run the push gate and, with `--with-suite`, the suite in the same process."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    with_suite = "--with-suite" in arguments
    arguments = [argument for argument in arguments if argument != "--with-suite"]
    status = _gate_main(arguments, seams=seams)
    if not with_suite or status != 0 or "--push" not in arguments:
        return status
    active = EntrySeams() if seams is None else seams
    if active.suite is not None:
        return active.suite()
    command = [sys.executable, "-m", "scripts.tests.run", "--push"]
    if "--verbose" in arguments:
        command.append("--verbose")
    return subprocess.run(command, cwd=project_cfg.BASE_DIR, check=False).returncode


if __name__ == "__main__":
    title = "Push checks" if "--with-suite" in sys.argv[1:] else "Review gate"
    code = terminal.reexec_in_visible_console("scripts.review", sys.argv[1:], title)
    if code is not None:
        raise SystemExit(code)
    sys.argv = [sys.argv[0], *[argument for argument in sys.argv[1:] if argument != terminal.FLAG]]
    if consent.full_run_refused("scripts.review", sys.argv[1:]):
        print(
            "[REFUSE] the content gate runs through the git hooks: --commit checks the scoped change and "
            "--push checks the scoped range plus the periodic full run when due; "
            f"{consent.FLAG} is not a bypass for this entry point. Run the local gate with --local, both gates "
            "with --all, or commit for the scoped run when iterating.",
            flush=True,
        )
        raise SystemExit(2)
    raise SystemExit(main())
