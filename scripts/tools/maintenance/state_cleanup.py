"""Prune regenerable state: orphaned temp extractions, aborted downloads, old logs."""

import argparse
import json
import os
import shutil
import stat
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.shared import file_sets
from scripts.shared.io import sizes
from scripts.shared.retention import KEEP_SUITE_RUNS
from scripts.shared.tables import render_table

type CommitRecords = Iterable[tuple[str, Sequence[str]]]
type CommitSource = Callable[[], CommitRecords]


def path_size(path: Path) -> int:
    """Bytes a file or a folder tree holds, from one scandir pass. An unreadable entry counts as zero."""
    try:
        if path.is_file():
            return path.stat().st_size
    except OSError:
        return 0
    return sizes.tree_usage(path)[1]


def clear_read_only(function, target, _error) -> None:
    """Git objects are written read-only, and Windows refuses to unlink them until the bit is cleared."""
    try:
        os.chmod(target, stat.S_IWRITE)
        function(target)
    except OSError:
        pass


def _remove(path: Path) -> bool:
    """Remove one artifact. A locked or vanished entry never counts as freed space.

    a running service can keep its log open. Leave it
    for the next prune and say why
    """
    try:
        if path.is_dir():
            shutil.rmtree(path, onexc=clear_read_only)
        else:
            path.unlink(missing_ok=True)
    except FileNotFoundError:
        return True
    except OSError as error:
        print(f"[WARN] Could not remove {path}: {error}")
        return False
    return True


KEEP_UPDATES = 2
KEEP_REVIEW_LOGS = 2
KEEP_LOG_ENTRIES = 2
KEEP_EXTRACTIONS = 2
MIN_EXTRACTION_AGE_HOURS = 24
SPECIAL_LOG_AREAS = frozenset({"shared/review", "shared/framework_updates"})
FRAMEWORK_CACHE_DIRS = (
    project_cfg.LLAMACPP_FRAMEWORK_DIR / "additions/sccache/cache",
    project_cfg.COMFYUI_ROCM_DIR / "triton-cache",
)
TOOL_CACHE_DIRS = (project_cfg.TOOL_BUN_CACHE_DIR, project_cfg.TOOL_UV_DIR / "cache")


def _remove_paths(paths: list[Path], dry_run: bool) -> tuple[int, int]:
    """Remove these artifacts, returning the count and bytes freed."""
    count = freed = 0
    for path in paths:
        size = path_size(path)
        if not dry_run and not _remove(path):
            continue
        count += 1
        freed += size
    return count, freed


def _prune_entries(
    paths, cutoff: float, dry_run: bool, remover: Callable[[Path], bool] | None = None
) -> tuple[int, int]:
    remove = _remove if remover is None else remover
    count = freed = 0
    for path in paths:
        try:
            if path.stat().st_mtime >= cutoff:
                continue
        except OSError:
            continue
        size = path_size(path)
        if not dry_run and not remove(path):
            continue
        count += 1
        freed += size
    return count, freed


def _prune(
    pattern: str,
    root: Path,
    cutoff: float,
    dry_run: bool,
    recursive: bool = True,
    *,
    remover: Callable[[Path], bool] | None = None,
) -> tuple[int, int]:
    """Remove entries under `root` matching `pattern` whose mtime is older than `cutoff`."""
    if not root.is_dir():
        return 0, 0
    entries = root.rglob(pattern) if recursive else root.glob(pattern)
    return _prune_entries(entries, cutoff, dry_run, remover)


def _prune_update_logs(dry_run: bool) -> tuple[int, int]:
    """Keep the two newest framework updates: the current one and the last working one."""
    root = project_cfg.component("shared").logs_dir / "framework_updates"
    if not root.is_dir():
        return 0, 0
    folders = sorted(path for path in root.iterdir() if path.is_dir())
    legacy = sorted(path for path in root.iterdir() if path.is_file())
    stale = [*folders[:-KEEP_UPDATES], *legacy[:-KEEP_UPDATES]]
    return _remove_paths(stale, dry_run)


def _prune_extractions(
    root: Path,
    dry_run: bool,
    keep: int = KEEP_EXTRACTIONS,
    min_age_hours: float = MIN_EXTRACTION_AGE_HOURS,
    *,
    collect: Callable[[Path], Iterable[Path]] | None = None,
) -> tuple[int, int]:
    """Keep the newest few `_MEI*` extractions: one belongs to a launch, and the rest are debris.

    ties break by name: extraction folders created in
    one second keep a stable order
    """
    if not root.is_dir():
        return 0, 0
    entries: list[tuple[float, str, Path]] = []
    candidates = root.glob("_MEI*") if collect is None else collect(root)
    for path in candidates:
        try:
            entries.append((path.stat().st_mtime, path.name, path))
        except OSError:
            continue
    entries.sort(reverse=True)
    youngest = time.time() - min_age_hours * 3600
    count = freed = 0
    for modified, _name, path in entries[keep:]:
        if modified >= youngest:
            continue
        size = path_size(path)
        if not dry_run and not _remove(path):
            continue
        count += 1
        freed += size
    return count, freed


def _prune_review_reports(dry_run: bool, *, root: Path | None = None) -> tuple[int, int]:
    """Keep the latest gate report and the one before it, in the tree the gate writes them to."""
    selected = project_cfg.component("shared").generated_dir / "code_review" if root is None else root
    if not selected.is_dir():
        return 0, 0
    folders = sorted(path for path in selected.iterdir() if path.is_dir())
    return _remove_paths(folders[:-KEEP_REVIEW_LOGS], dry_run)


def _prune_launch_cache(cutoff: float, dry_run: bool, *, root: Path | None = None) -> tuple[int, int]:
    """Drop launch scratch entries past the age floor. The directory refills on demand."""
    selected = base_cfg.LAUNCH.temp_dir if root is None else root
    if not selected.is_dir():
        return 0, 0
    count = freed = 0
    for path in selected.iterdir():
        if path.name.startswith("_MEI"):
            continue
        try:
            age = path.stat().st_mtime
        except OSError:
            continue
        if age >= cutoff:
            continue
        size = path_size(path)
        if not dry_run and not _remove(path):
            continue
        count += 1
        freed += size
    return count, freed


def _stale_cache_files(root: Path, cutoff: float) -> list[Path]:
    """Files under the cache tree past the cap."""
    stale: list[Path] = []
    for path in sorted(root.rglob("*")):
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                stale.append(path)
        except OSError:
            continue
    return stale


def _prune_empty_model_folders(dry_run: bool, *, root: Path | None = None) -> tuple[int, float]:
    """Drop truly empty folders under the models tree. Downloads recreate them on demand.

    Hidden cache folders (`.cache`, `.hub-*`, `.locks`) are left alone: the hub owns their
    lifecycle. Only folders with no files at all, bottom-up, are removed.
    """
    selected = project_cfg.HF_MODELS_DIR if root is None else root
    if not selected.is_dir():
        return 0, 0.0
    removed = 0
    for folder in sorted((item for item in selected.rglob("*") if item.is_dir()), reverse=True):
        if any(part.startswith(".") for part in folder.parts):
            continue
        try:
            if any(folder.iterdir()):
                continue
        except OSError:
            continue
        if dry_run:
            removed += 1
            continue
        try:
            folder.rmdir()
            removed += 1
        except OSError:
            continue
    return removed, 0.0


def _drop_empty_folders(root: Path) -> None:
    """A folder the sweep emptied would otherwise stay behind as a level nothing uses."""
    for folder in sorted((item for item in root.rglob("*") if item.is_dir()), reverse=True):
        try:
            if not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            continue


def _prune_cache_root(cutoff: float, dry_run: bool, *, state_dir: Path | None = None) -> tuple[int, int]:
    """Files under the cache dir past the age cap, then the folders they leave empty."""
    root = (project_cfg.STATE_DIR if state_dir is None else state_dir) / "cache"
    if not root.is_dir():
        return 0, 0
    count, freed = _remove_paths(_stale_cache_files(root, cutoff), dry_run)
    if count and not dry_run:
        _drop_empty_folders(root)
    return count, freed


def _unpushed_commit_logs(logs: list[Path], records: CommitRecords | None = None) -> set[Path]:
    """Commit-stage gate records that still back an unpushed commit's push reuse."""
    pending = (
        ((file_sets.commit_tree(sha), file_sets.commit_paths(sha)) for sha in file_sets.unpushed_commits())
        if records is None
        else records
    )
    signatures = {(tree, tuple(sorted(paths))) for tree, paths in pending}
    if not signatures:
        return set()
    kept: set[Path] = set()
    for path in logs:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or data.get("stage") != "commit":
            continue
        if (str(data.get("tree") or ""), tuple(sorted(data.get("changed") or []))) in signatures:
            kept.add(path)
    return kept


def _prune_review_logs(
    dry_run: bool, *, root: Path | None = None, unpushed: CommitSource | None = None
) -> tuple[int, int]:
    """Keep the latest gate runs plus the records unpushed commits still reuse at push."""
    selected = project_cfg.REVIEW_LOGS_DIR if root is None else root
    if not selected.is_dir():
        return (0, 0)
    logs = sorted(selected.glob("*.json"))
    records = None if unpushed is None else unpushed()
    keep = set(logs[-KEEP_REVIEW_LOGS:]) | _unpushed_commit_logs(logs, records)
    return _remove_paths([path for path in logs if path not in keep], dry_run)


def _prune_log_areas(dry_run: bool) -> tuple[int, int]:
    """Keep the two newest entries in each log area, so a per-run log cannot pile up."""
    root = project_cfg.LOGS_DIR
    count = freed = 0
    for area in [root, *(path for path in root.rglob("*") if path.is_dir())]:
        relative = str(area.relative_to(root)).replace("\\\\", "/")
        if any(relative == special or relative.startswith(special + "/") for special in SPECIAL_LOG_AREAS):
            continue
        try:
            if len(area.relative_to(root).parts) > 4 or not any(entry.is_file() for entry in area.iterdir()):
                continue
            entries = [*area.glob("*")]
            files = [entry for entry in entries if entry.is_file()]
        except OSError:
            continue
        stale = _stale_by_time(files, KEEP_LOG_ENTRIES)
        for path in stale:
            size = path_size(path)
            if not dry_run and not _remove(path):
                continue
            count += 1
            freed += size
    builds = root / "framework-builds"
    if builds.is_dir():
        for path in _stale_entries([*builds.glob("*")], KEEP_LOG_ENTRIES):
            size = path_size(path)
            if not dry_run and not _remove(path):
                continue
            count += 1
            freed += size
    return count, freed


def _stale_entries(entries: list[Path], keep: int) -> list[Path]:
    """Everything but the newest `keep` entries, ordered by name because a run name is a stamp."""
    ordered = sorted(entries, key=lambda path: path.name)
    return ordered[:-keep] if keep else ordered


def _stale_by_time(entries: list[Path], keep: int) -> list[Path]:
    """Everything but the newest `keep` entries by mtime, for log areas whose names are not stamps."""
    ordered = sorted(entries, key=lambda path: path.stat().st_mtime)
    return ordered[:-keep] if keep else ordered


def _run_folders(root: Path) -> list[Path]:
    """Run folders under `root`: a populated leaf named with the epoch stamp `CasePaths` writes."""
    found: list[Path] = []
    for path in root.rglob("*"):
        try:
            if path.is_dir() and path.name.isdigit() and len(path.name) >= 15 and any(path.iterdir()):
                found.append(path)
        except OSError:
            continue
    return found


def _prune_suite_runs(dry_run: bool, *, root: Path | None = None) -> tuple[int, int]:
    """Suite runs land under `STATE_DIR/test/runs`.

    Keep the newest few per case, because a test that builds paths writes a run folder of its own and an age window
    alone let 62,000 of them accumulate.
    a run sits under its case's outcome and a date. Grouping by the outcome bounds it across days
    a date folder that lost its last run would otherwise stay behind as an empty level
    """
    run_root = project_cfg.TEMP_RUNS_DIR if root is None else root
    cases: dict[Path, list[Path]] = {}
    for run in _run_folders(run_root):
        cases.setdefault(run.parent.parent, []).append(run)
    count = freed = 0
    for runs in cases.values():
        for path in sorted(runs, key=lambda item: item.name)[:-KEEP_SUITE_RUNS]:
            size = path_size(path)
            if not dry_run and not _remove(path):
                continue
            count += 1
            freed += size
    if not dry_run:
        for folder in sorted(run_root.glob("*/*/*/*"), reverse=True):
            try:
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
            except OSError:
                continue
    return count, freed


def _old_hub_partials(files: list[Path], cutoff: float) -> tuple[list[Path], list[Path]]:
    """Old `.partial` files and the files that make a snapshot complete."""
    partials = [path for path in files if path.name.endswith(".partial")]
    old = []
    for path in partials:
        try:
            if path.stat().st_mtime < cutoff:
                old.append(path)
        except OSError:
            continue
    complete = [path for path in files if not path.name.endswith(".partial") and path.name != ".download_manifest.json"]
    return old, complete


def _drop_empty_hub_repos(root: Path) -> None:
    for repo in sorted(root.glob("*--*")):
        snapshots = repo / "snapshots"
        try:
            if snapshots.is_dir() and not any(snapshots.iterdir()):
                snapshots.rmdir()
            if repo.is_dir() and not any(repo.iterdir()):
                repo.rmdir()
        except OSError:
            continue


def _prune_hub_partials(cutoff: float, dry_run: bool, *, root: Path | None = None) -> tuple[int, int]:
    """Drop stale Hugging Face Hub partial downloads and snapshots with no complete files.

    Only snapshot folders under repo caches are read. Complete blobs, refs and snapshots stay untouched.
    """
    selected = project_cfg.HF_HOME_DIR / "hub" if root is None else root
    if not selected.is_dir():
        return 0, 0
    count = freed = 0
    for snapshot in sorted(selected.glob("*/snapshots/*")):
        if not snapshot.is_dir():
            continue
        files = [path for path in snapshot.rglob("*") if path.is_file()]
        old, complete = _old_hub_partials(files, cutoff)
        if not old:
            continue
        partials = [path for path in files if path.name.endswith(".partial")]
        if not complete and len(old) == len(partials):
            size = path_size(snapshot)
            if dry_run or _remove(snapshot):
                count += 1
                freed += size
            continue
        for path in old:
            size = path_size(path)
            if dry_run or _remove(path):
                count += 1
                freed += size
    if not dry_run:
        _drop_empty_hub_repos(selected)
    return count, freed


def _prune_scratch_files(cutoff: float, dry_run: bool, *, root: Path | None = None) -> tuple[int, int]:
    """Loose files and folders in the scratch dir past the age cap.

    Test runs live in a sibling tree with their own pruner.
    """
    selected = project_cfg.TEMP_ROOT / "scratch" if root is None else root
    if not selected.is_dir():
        return 0, 0
    return _prune_entries(selected.iterdir(), cutoff, dry_run)


def _prune_graphify(cache_cutoff: float, dry_run: bool) -> tuple[int, float]:
    """Graphify cache entries and dated snapshots past the cache window. Both regenerate from source."""
    root = project_cfg.GRAPHIFY_OUT_DIR
    if not root.is_dir():
        return (0, 0.0)
    count = 0
    freed = 0.0
    for entry in root.iterdir():
        if not entry.is_dir() or len(entry.name) != 10 or entry.name[4] != "-":
            continue
        if entry.stat().st_mtime >= cache_cutoff:
            continue
        files = [item for item in entry.rglob("*") if item.is_file()]
        freed += path_size(entry)
        count += len(files)
        if not dry_run and not _remove(entry):
            count -= len(files)
            freed -= path_size(entry)
    cache = root / "cache"
    if cache.is_dir():
        cache_count, cache_freed = _prune_cache_tree(cache, cache_cutoff, dry_run)
        count += cache_count
        freed += cache_freed
    return (count, freed)


def _prune_cache_tree(root: Path, cache_cutoff: float, dry_run: bool) -> tuple[int, float]:
    """Delete stale files in one cache tree and empty the folders they leave."""
    count = 0
    freed = 0.0
    for path in sorted(root.rglob("*")):
        try:
            if not path.is_file() or path.stat().st_mtime >= cache_cutoff:
                continue
            size = path.stat().st_size
        except OSError:
            continue
        if not dry_run and not _remove(path):
            continue
        count += 1
        freed += size
    if not dry_run:
        _drop_empty_folders(root)
    return count, freed


def _prune_cache_dirs(cache_cutoff: float, dry_run: bool, roots: Sequence[Path]) -> tuple[int, float]:
    """Delete stale files in each cache dir and any folders they empty."""
    count = 0
    freed = 0.0
    for root in roots:
        if not root.is_dir():
            continue
        root_count, root_freed = _prune_cache_tree(root, cache_cutoff, dry_run)
        count += root_count
        freed += root_freed
    return count, freed


def _prune_run_temps(cutoff: float, dry_run: bool, *, roots: Sequence[Path] | None = None) -> tuple[int, float]:
    """Staging folders inside old evidence runs.

    `temp/` holds run working copies (runtime DLLs staged for a probe, scratch inputs), never the
    report or logs a decision cites, so an aged run's temp tree is regenerable bulk.
    """
    count = 0
    freed = 0.0
    cutoff_ns = int(cutoff * 1e9)
    selected = (project_cfg.TEST_OUTPUT_DIR, project_cfg.BENCHMARK_OUTPUT_DIR) if roots is None else roots
    for root in selected:
        if not root.is_dir():
            continue
        for temp in root.rglob("temp"):
            run = temp.parent
            if not temp.is_dir() or not run.name.isdigit() or len(run.name) < 15 or int(run.name) >= cutoff_ns:
                continue
            size = path_size(temp)
            if not dry_run and not _remove(temp):
                continue
            count += 1
            freed += size
    return (count, freed)


def prune_generated(
    days: int, log_days: int, cache_days: int, dry_run: bool, clear_extractions: bool = False
) -> list[str]:
    """Prune every regenerable tree this workspace writes, one line per owner that had work.

    the framework fills this model cache on demand, so its hashed folders are the unit and a
      re-download is the cost. The longer window keeps a repeated comparison warm
    """
    now = time.time()
    cutoff = now - days * 86400
    log_cutoff = now - log_days * 86400
    cache_cutoff = now - cache_days * 86400
    downloads = project_cfg.DOWNLOADS_DIR
    extraction_limits = _extraction_limits(clear_extractions)
    steps: tuple[tuple[str, tuple[int, float]], ...] = (
        ("old run logs", _prune("*.log", project_cfg.LOGS_DIR, log_cutoff, dry_run)),
        ("aborted download blobs", _prune("*.incomplete", downloads, cutoff, dry_run)),
        ("aborted hub partials", _prune_hub_partials(cutoff, dry_run)),
        ("stale download locks", _prune("*.lock", downloads, cutoff, dry_run)),
        ("old suite run folders", _prune_suite_runs(dry_run)),
        ("stray scratch files", _prune_scratch_files(cutoff, dry_run)),
        ("old area logs", _prune_log_areas(dry_run)),
        ("old gate runs", _prune_review_logs(dry_run)),
        ("old gate reports", _prune_review_reports(dry_run)),
        ("old launch scratch entries", _prune_launch_cache(cache_cutoff, dry_run)),
        (
            "surplus launch extractions",
            _prune_extractions(
                base_cfg.LAUNCH.temp_dir, dry_run, extraction_limits["keep"], extraction_limits["min_age_hours"]
            ),
        ),
        ("old cache entries", _prune_cache_root(cache_cutoff, dry_run)),
        ("stale graphify cache", _prune_graphify(cache_cutoff, dry_run)),
        ("stale framework caches", _prune_cache_dirs(cache_cutoff, dry_run, FRAMEWORK_CACHE_DIRS)),
        ("stale tool caches", _prune_cache_dirs(cache_cutoff, dry_run, TOOL_CACHE_DIRS)),
        ("stale run staging", _prune_run_temps(cutoff, dry_run)),
        ("old framework updates", _prune_update_logs(dry_run)),
        ("empty model folders", _prune_empty_model_folders(dry_run)),
    )
    return [f"{label}: {count} item(s), {freed / 1e6:.1f} MB" for label, (count, freed) in steps if count]


def _extraction_limits(clear_extractions: bool) -> dict[str, int]:
    """The count and age bound for launch extractions. An explicit clear takes both away."""
    if clear_extractions:
        return {"keep": 0, "min_age_hours": 0}
    return {"keep": KEEP_EXTRACTIONS, "min_age_hours": MIN_EXTRACTION_AGE_HOURS}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7, help="Age before temp/download leftovers are pruned.")
    parser.add_argument("--log-days", type=int, default=30, help="Age before run logs are pruned.")
    parser.add_argument("--cache-days", type=int, default=30, help="Age in days before cached entries are pruned.")
    parser.add_argument(
        "--clear-extractions",
        action="store_true",
        help="Remove every launch extraction now, including one a young child may still own. Stop the services first.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Report what would be removed.")
    parser.add_argument("--scratch", action="store_true", help="Only prune loose scratch files.")
    args = parser.parse_args()
    if args.scratch:
        count, freed = _prune_scratch_files(time.time() - args.days * 86400, args.dry_run)
        if not count:
            print("[OK] No loose scratch files")
        else:
            verb = "[WOULD REMOVE]" if args.dry_run else "[REMOVED]"
            print(f"[INFO] {verb} {count} scratch file(s), {freed / 1_048_576:.1f} MiB")
        return 0
    report = prune_generated(args.days, args.log_days, args.cache_days, args.dry_run, args.clear_extractions)
    if not report:
        print("[OK] Nothing to prune")
        return 0
    print(render_table([["WOULD REMOVE" if args.dry_run else "REMOVED", line] for line in report], ("action", "path")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
