"""Clean the local trees: run evidence, the state logs the runner writes, and the trash itself."""

import argparse
import shutil
from collections.abc import Callable, Iterable
from datetime import date, datetime
from pathlib import Path

from src.benchmarks.shared.paths import cited_run_ids
from src.config import project_config as project_cfg
from src.config import trash
from src.shared.io.paths import display_path
from src.shared.io.sizes import human_size
from src.shared.retention import KEEP_BENCHMARK_RUNS, KEEP_PROBE_RUNS, KEEP_TEST_RUNS
from src.shared.section_output import save_findings
from src.shared.tables import render_table
from src.tools.maintenance import state_cleanup

OUTPUT_ROOTS = (project_cfg.TEST_OUTPUT_DIR, project_cfg.BENCHMARK_OUTPUT_DIR)
MAX_DEPTH = 7
EXPENSIVE = (project_cfg.BENCHMARK_OUTPUT_DIR, project_cfg.TEST_OUTPUT_DIR / "probes")
EXPENSIVE_KEEP, EXPENSIVE_DAYS = KEEP_BENCHMARK_RUNS, 90
CHEAP_KEEP, CHEAP_DAYS = KEEP_TEST_RUNS, 7
JUDGMENT_KEEP = 2
MAX_RUNS_PER_AREA = 20
TRASH_DAYS = 2


def _run_directories(root: Path, *, iterdir: Callable[[Path], Iterable[Path]] | None = None) -> list[Path]:
    """Every run directory under `root`: a leaf named with an epoch stamp, at most six levels down."""
    found: list[Path] = []
    for path in _walk(root, MAX_DEPTH, iterdir):
        try:
            populated = any(path.iterdir())
        except OSError:
            continue
        if path.name.isdigit() and len(path.name) >= 15 and populated:
            found.append(path)
    return found


def _group_of(run: Path) -> Path:
    """The case and outcome a run belongs to, which is its parent directory."""
    return run.parent


def _cited_runs() -> set[str]:
    """The run ids a tracked file names, so the evidence behind a written decision is kept."""
    return set(cited_run_ids())


def superseded(runs: list[Path], cited: set[str], keep: int | None = None, older_days: int | None = None) -> list[Path]:
    """Runs to move: superseded within their cost class, old enough, and not cited by a tracked file.

    The per-area ceiling can name a run the age rule already named, so the result is deduplicated:
    moving one path twice would double-count its bytes and fail the second move.
    """
    by_group: dict[Path, list[Path]] = {}
    for run in runs:
        by_group.setdefault(_group_of(run), []).append(run)
    stale: list[Path] = []
    for group in by_group.values():
        ordered = sorted(group, key=lambda path: path.name, reverse=True)
        expensive = _expensive(ordered[0])
        kept = keep if keep is not None else (_keep_for(ordered[0], expensive))
        age = older_days if older_days is not None else (EXPENSIVE_DAYS if expensive else CHEAP_DAYS)
        for run in ordered[kept:]:
            if run.name in cited or _age_days(run) <= age:
                continue
            stale.append(run)
    return list(dict.fromkeys([*stale, *_over_area_cap(runs, cited)]))


def _keep_for(run: Path, expensive: bool) -> int:
    """Runs kept for one group: probes keep latest and previous, benchmarks keep their ladder."""
    try:
        relative = run.relative_to(project_cfg.TEST_OUTPUT_DIR)
    except ValueError:
        relative = None
    if relative is not None and relative.parts and relative.parts[0] == "probes":
        return KEEP_PROBE_RUNS
    return EXPENSIVE_KEEP if expensive else CHEAP_KEEP


def _over_area_cap(runs: list[Path], cited: set[str]) -> list[Path]:
    """Runs beyond the per-area ceiling, newest kept first, with a cited run never dropped."""
    by_area: dict[str, list[Path]] = {}
    for run in runs:
        by_area.setdefault(_area_of(run), []).append(run)
    extra: list[Path] = []
    for area in by_area.values():
        ordered = sorted(area, key=lambda path: path.name, reverse=True)
        extra.extend(run for run in ordered[MAX_RUNS_PER_AREA:] if run.name not in cited)
    return extra


def _area_of(run: Path) -> str:
    """The area and case a run belongs to, read from the evidence root rather than by depth."""
    for root in OUTPUT_ROOTS:
        try:
            parts = run.relative_to(root).parts
        except ValueError:
            continue
        return "/".join(parts[:2])
    return "/".join(run.parts[-5:-3])


def _logical_marker(root: Path) -> str:
    """The workspace-relative prefix a temp test tree mirrors for one expensive output root."""
    if root.is_relative_to(project_cfg.BASE_DIR):
        return root.relative_to(project_cfg.BASE_DIR).as_posix() + "/"
    if root.is_relative_to(project_cfg.DATA_DIR):
        return f"{project_cfg.DATA_DIR.name}/{root.relative_to(project_cfg.DATA_DIR).as_posix()}/"
    return root.as_posix() + "/"


def _expensive(run: Path) -> bool:
    """Whether this run came from a benchmark or a live probe, which costs time to repeat."""
    target = run.resolve()
    if any(target.is_relative_to(root.resolve()) for root in EXPENSIVE):
        return True
    relative = str(run).replace("\\", "/")
    return any(_logical_marker(root) in relative for root in EXPENSIVE)


def _age_days(path: Path) -> int:
    """Whole days since the run directory last changed. A vanished run counts as stale."""
    try:
        changed = path.stat().st_mtime
    except OSError:
        return 10**6
    return (datetime.now() - datetime.fromtimestamp(changed)).days


def move_to_trash(paths: list[Path], stamp: str, dry_run: bool) -> int:
    """Move each path under its `trash_dir()` folder, keeping its relative place. Return how many moved.

    a suite may be writing or removing a run
    while cleanup works
    """
    moved = 0
    for path in paths:
        target = trash.trash_dir(stamp) / "cleanup" / path.relative_to(project_cfg.BASE_DIR)
        if dry_run:
            print(f"[WOULD MOVE] {path} -> {target}")
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(target))
        except OSError:
            continue
        moved += 1
    return moved


def _trash_days(trash_root: Path | None = None) -> list[tuple[Path, int]]:
    """Each dated trash folder and the bytes it holds, newest first."""
    days: list[tuple[Path, int]] = []
    root = trash.trash_root() if trash_root is None else trash_root
    if not root.is_dir():
        return days
    for folder in sorted(root.iterdir(), reverse=True):
        if folder.is_dir() and folder.name[:10].count("-") == 2:
            days.append((folder, state_cleanup.path_size(folder)))
    return days


def _expired_days(older_than: int, trash_root: Path | None = None) -> list[tuple[Path, int]]:
    """Dated folders old enough to delete. `empty_trash` and its dry run share the one age rule."""
    today = date.today()
    expired: list[tuple[Path, int]] = []
    for folder, size in _trash_days(trash_root):
        try:
            day = datetime.strptime(folder.name[:10], "%Y-%m-%d").date()
        except ValueError:
            continue
        if (today - day).days >= older_than:
            expired.append((folder, size))
    return expired


def _remove_tree(path: Path) -> bool:
    """Remove one tree. A locked file such as a loaded DLL is left for the next prune run.

    The running program holds it, so deleting it now is impossible. Leaving the rest of the
    folder behind would abort the whole expiry sweep, so report the leftover instead.
    """
    try:
        shutil.rmtree(path, onexc=state_cleanup.clear_read_only)
    except OSError as error:
        print(f"[WARN] Could not remove {path}: {error}")
        return False
    if path.exists():
        remaining = state_cleanup.path_size(path)
        print(f"[WARN] Locked trash entry: {path} | {remaining} bytes remain | next prune retries")
        return False
    return True


def _empty_trash(older_than: int, trash_root: Path | None = None) -> int:
    """Delete dated trash folders older than `older_than` days. This is the only deletion in the tool."""
    removed = 0
    for folder, _ in _expired_days(older_than, trash_root):
        if _remove_tree(folder):
            removed += 1
    return removed


def expired_trash(trash_root: Path | None = None) -> list[tuple[Path, int]]:
    """Dated folders past `TRASH_DAYS`. This is the audit list and never deletes anything."""
    return _expired_days(TRASH_DAYS, trash_root)


def prune_trash() -> int:
    """Delete the dated trash folders past `TRASH_DAYS`. The gate calls this, so trash cannot pile up."""
    return _empty_trash(TRASH_DAYS)


def _judgment_generations(root: Path | None = None) -> list[Path]:
    """Generation folders beyond the newest two in each judgment case. Loose files are not generations."""
    root = project_cfg.JUDGMENT_DIR if root is None else root
    if not root.is_dir():
        return []

    def changed(path: Path) -> tuple[float, str]:
        try:
            return path.stat().st_mtime, path.name
        except OSError:
            return 0.0, path.name

    stale: list[Path] = []
    for case in root.iterdir():
        if not case.is_dir():
            continue
        generations = sorted((item for item in case.iterdir() if item.is_dir()), key=changed, reverse=True)
        stale.extend(generations[JUDGMENT_KEEP:])
    return stale


def prune_outputs(dry_run: bool, keep: int | None = None, older_days: int | None = None) -> tuple[int, float]:
    """Move superseded run evidence and old judgment generations to trash. Returns count and bytes."""
    runs = [run for root in OUTPUT_ROOTS if root.is_dir() for run in _run_directories(root)]
    stale = superseded(runs, _cited_runs(), keep=keep, older_days=older_days) if runs else []
    stale += _judgment_generations()
    if not stale:
        return 0, 0.0
    freed = sum(state_cleanup.path_size(run) for run in stale)
    move_to_trash(stale, date.today().isoformat(), dry_run)
    return len(stale), freed


def _empty(older_than: int, dry_run: bool) -> int:
    """Report or delete the dated trash folders older than `older_than` days."""
    if dry_run:
        days = [(str(folder), human_size(size)) for folder, size in _expired_days(older_than)]
        if days:
            print(render_table(days, ("trash day", "size")))
        else:
            print(f"[INFO] no dated trash folder is {older_than} day(s) old or more")
        return 0
    print(f"[INFO] deleted {_empty_trash(older_than)} dated trash folder(s)")
    return 0


def _walk(root: Path, depth: int, iterdir: Callable[[Path], Iterable[Path]] | None = None):
    """Yield every readable directory under `root`, stopping at `depth` levels."""
    if depth <= 0 or not root.is_dir():
        return
    try:
        entries = list(root.iterdir() if iterdir is None else iterdir(root))
    except OSError:
        return
    for entry in entries:
        try:
            directory = entry.is_dir() and not entry.is_symlink()
        except OSError:
            continue
        if directory:
            yield entry
            yield from _walk(entry, depth - 1, iterdir)


def _validate_options(parser: argparse.ArgumentParser, options: argparse.Namespace) -> None:
    """Reject contradictory selectors and retention values before any cleanup starts."""
    if not options.apply and not options.dry_run:
        options.dry_run = True
    if options.dry_run and options.apply:
        parser.error("choose --dry-run or --apply, not both")
    if options.keep is not None and options.keep < 0:
        parser.error("--keep must not be negative")
    if options.older_than is not None and options.older_than < 0:
        parser.error("--older-than must not be negative")
    if options.empty_trash is not None and options.empty_trash < 0:
        parser.error("--empty-trash must not be negative")
    if (options.keep is not None or options.older_than is not None) and not options.outputs:
        parser.error("--keep and --older-than require --outputs")


def main(arguments: list[str] | None = None, *, pruner: Callable[..., list[str]] | None = None) -> int:
    """Report or perform the cleanup. Without a selector it reports every tree and changes nothing."""
    parser = argparse.ArgumentParser(description="Prune superseded run evidence, state logs and the trash.")
    parser.add_argument("--outputs", action="store_true", help="move superseded runs out of the evidence roots")
    parser.add_argument("--state", action="store_true", help="prune old state logs through state_cleanup")
    parser.add_argument("--keep", type=int, help="runs to keep per case, overriding the cost class")
    parser.add_argument("--older-than", type=int, help="age floor in days, overriding the cost class")
    parser.add_argument("--empty-trash", type=int, metavar="DAYS", help="delete dated trash folders older than DAYS")
    parser.add_argument("--dry-run", action="store_true", help="report without moving or deleting")
    parser.add_argument("--apply", action="store_true", help="carry the changes out")
    options = parser.parse_args(arguments)
    _validate_options(parser, options)
    selected = options.outputs or options.state or options.empty_trash is not None
    if not selected:
        print("[INFO] nothing selected; pass --outputs, --state or --empty-trash DAYS")
        all_days = _trash_days()
        days = [(str(folder), human_size(size)) for folder, size in all_days[:10]]
        if days:
            print(render_table(days, ("trash day", "size")))
        if len(all_days) > 10:
            saved = save_findings([f"{folder}: {human_size(size)}" for folder, size in all_days])
            print(
                f"[WARN] {len(all_days) - 10} further trash day(s) not shown; full list of {len(all_days)}: "
                f"{display_path(saved)}"
            )
        return 0
    status = 0
    if options.outputs:
        count, freed = prune_outputs(options.dry_run, keep=options.keep, older_days=options.older_than)
        print(f"[INFO] {count} superseded run(s), {human_size(freed)}")
    if options.state:
        prune = state_cleanup.prune_generated if pruner is None else pruner
        for line in prune(7, 30, 30, options.dry_run):
            print(f"[INFO] {'[WOULD REMOVE]' if options.dry_run else '[REMOVED]'} {line}")
    if options.empty_trash is not None:
        status |= _empty(options.empty_trash, options.dry_run)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
