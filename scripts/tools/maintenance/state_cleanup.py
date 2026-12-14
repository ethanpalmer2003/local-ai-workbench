"""Prune regenerable state: orphaned temp extractions, aborted downloads, old logs.

Everything here is an artifact a run rewrites from a source of truth, so it is deleted rather than moved to
trash. Evidence a tracked file cites, and anything moved out of a tree, belongs to
[cleanup](cleanup.py), which moves it and owns deleting the trash.
"""

import argparse
import json
import os
import shutil
import stat
import time
from pathlib import Path

from scripts.config import launcher_config as cfg
from scripts.config import project_config as project_cfg
from scripts.shared import file_sets
from scripts.shared.retention import KEEP_SUITE_RUNS
from scripts.shared.tables import render_table


def path_size(path: Path) -> int:
    """Bytes a file or a folder tree holds, from one scandir pass. An unreadable entry counts as zero."""
    try:
        if path.is_file():
            return path.stat().st_size
    except OSError:
        return 0
    total = 0
    pending = [path]
    while pending:
        try:
            entries = list(os.scandir(pending.pop()))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    total += entry.stat().st_size
            except OSError:
                continue
    return total


def _clear_read_only(function, target, _error) -> None:
    """Git objects are written read-only, and Windows refuses to unlink them until the bit is cleared."""
    try:
        os.chmod(target, stat.S_IWRITE)
        function(target)
    except OSError:
        pass


def _remove(path: Path) -> bool:
    """Remove one artifact. A locked or vanished entry never counts as freed space."""
    try:
        if path.is_dir():
            shutil.rmtree(path, onexc=_clear_read_only)
        else:
            path.unlink(missing_ok=True)
    except FileNotFoundError:
        return True
    except OSError as error:
        # a running service can keep its log open. Leave it for the next prune and say why
        print(f"[WARN] Could not remove {path}: {error}")
        return False
    return True


# the current update and the last working one are all a repair needs
KEEP_UPDATES = 2
# the same shape for the gate history: the latest run and the one before it
KEEP_REVIEW_LOGS = 2
# every other log area keeps the latest entry and the one before it
KEEP_LOG_ENTRIES = 2
# a PyInstaller extraction lasts one launch, so the count bound matters more than its age. A young one is
#   never touched because a running child may still own it. Each copy is ~200 MiB here, so twenty was four GiB.
KEEP_EXTRACTIONS = 2
MIN_EXTRACTION_AGE_HOURS = 24
# handled by their own rules above
SPECIAL_LOG_AREAS = frozenset({"shared/review", "shared/framework_updates"})
# a suite test that builds paths writes a run folder, so the count bound, not the age window, keeps the root small
# KEEP_SUITE_RUNS is imported from shared.retention, the one owner of the keep numbers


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


def prune(pattern: str, root: Path, cutoff: float, dry_run: bool, recursive: bool = True) -> tuple[int, int]:
    """Remove entries under `root` matching `pattern` whose mtime is older than `cutoff`."""
    if not root.is_dir():
        return 0, 0
    count = freed = 0
    for path in root.rglob(pattern) if recursive else root.glob(pattern):
        try:
            if path.stat().st_mtime >= cutoff:
                continue
        except OSError:
            continue
        size = path_size(path)
        if not dry_run and not _remove(path):
            continue
        count += 1
        freed += size
    return count, freed


def prune_update_logs(dry_run: bool) -> tuple[int, int]:
    """Keep the two newest framework updates: the current one and the last working one."""
    root = project_cfg.component("shared").logs_dir / "framework_updates"
    if not root.is_dir():
        return 0, 0
    folders = sorted(path for path in root.iterdir() if path.is_dir())
    legacy = sorted(path for path in root.iterdir() if path.is_file())
    stale = [*folders[:-KEEP_UPDATES], *legacy[:-KEEP_UPDATES]]
    return _remove_paths(stale, dry_run)


def prune_extractions(
    root: Path, dry_run: bool, keep: int = KEEP_EXTRACTIONS, min_age_hours: float = MIN_EXTRACTION_AGE_HOURS
) -> tuple[int, int]:
    """Keep the newest few `_MEI*` extractions: one belongs to a launch, and the rest are debris."""
    if not root.is_dir():
        return 0, 0
    # ties break by name: extraction folders created in one second keep a stable order
    entries: list[tuple[float, str, Path]] = []
    for path in root.glob("_MEI*"):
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


def prune_review_reports(dry_run: bool) -> tuple[int, int]:
    """Keep the latest gate report and the one before it, in the tree the gate writes them to."""
    root = project_cfg.component("shared").generated_dir / "code_review"
    if not root.is_dir():
        return 0, 0
    folders = sorted(path for path in root.iterdir() if path.is_dir())
    return _remove_paths(folders[:-KEEP_REVIEW_LOGS], dry_run)


def prune_launch_cache(cutoff: float, dry_run: bool) -> tuple[int, int]:
    """Drop launch scratch entries past the age floor. The directory refills on demand."""
    root = cfg.LAUNCH.temp_dir
    if not root.is_dir():
        return 0, 0
    count = freed = 0
    for path in root.iterdir():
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


def _outside_launch(path: Path, launch: Path) -> bool:
    """True for anything the launch scratch rules do not already own."""
    return launch not in path.parents and path != launch


def _stale_cache_files(root: Path, launch: Path, cutoff: float) -> list[Path]:
    """Files under the cache tree past the cap, leaving the launch scratch tree to its own rules."""
    stale: list[Path] = []
    for path in sorted(root.rglob("*")):
        try:
            if _outside_launch(path, launch) and path.is_file() and path.stat().st_mtime < cutoff:
                stale.append(path)
        except OSError:
            continue
    return stale


def _drop_empty_folders(root: Path, launch: Path) -> None:
    """A folder the sweep emptied would otherwise stay behind as a level nothing uses."""
    for folder in sorted((item for item in root.rglob("*") if item.is_dir()), reverse=True):
        if not _outside_launch(folder, launch):
            continue
        try:
            if not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            continue


def prune_cache_root(cutoff: float, dry_run: bool) -> tuple[int, int]:
    """Files under `CACHE_DIR` past the age cap, then the folders they leave empty."""
    root = project_cfg.STATE_DIR / "cache"
    launch = cfg.LAUNCH.temp_dir
    if not root.is_dir():
        return 0, 0
    count, freed = _remove_paths(_stale_cache_files(root, launch, cutoff), dry_run)
    if count and not dry_run:
        _drop_empty_folders(root, launch)
    return count, freed


def _unpushed_commit_logs(logs: list[Path]) -> set[Path]:
    """Commit-stage gate records that still back an unpushed commit's push reuse."""
    commits = file_sets.unpushed_commits()
    if not commits:
        return set()
    signatures = {(file_sets.commit_tree(sha), tuple(sorted(file_sets.commit_paths(sha)))) for sha in commits}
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


def prune_review_logs(dry_run: bool) -> tuple[int, int]:
    """Keep the latest gate runs plus the records unpushed commits still reuse at push."""
    root = project_cfg.REVIEW_LOGS_DIR
    if not root.is_dir():
        return 0, 0
    logs = sorted(root.glob("*.json"))
    keep = set(logs[-KEEP_REVIEW_LOGS:]) | _unpushed_commit_logs(logs)
    return _remove_paths([path for path in logs if path not in keep], dry_run)


def prune_log_areas(dry_run: bool) -> tuple[int, int]:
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
        stale = stale_by_time(files, KEEP_LOG_ENTRIES)
        for path in stale:
            size = path_size(path)
            if not dry_run and not _remove(path):
                continue
            count += 1
            freed += size
    builds = root / "framework-builds"
    if builds.is_dir():
        for path in stale_entries([*builds.glob("*")], KEEP_LOG_ENTRIES):
            size = path_size(path)
            if not dry_run and not _remove(path):
                continue
            count += 1
            freed += size
    return count, freed


def stale_entries(entries: list[Path], keep: int) -> list[Path]:
    """Everything but the newest `keep` entries, ordered by name because a run name is a stamp."""
    ordered = sorted(entries, key=lambda path: path.name)
    return ordered[:-keep] if keep else ordered


def stale_by_time(entries: list[Path], keep: int) -> list[Path]:
    """Everything but the newest `keep` entries by mtime, for log areas whose names are not stamps."""
    ordered = sorted(entries, key=lambda path: path.stat().st_mtime)
    return ordered[:-keep] if keep else ordered


def run_folders(root: Path) -> list[Path]:
    """Run folders under `root`: a populated leaf named with the epoch stamp `CasePaths` writes."""
    found: list[Path] = []
    for path in root.rglob("*"):
        try:
            if path.is_dir() and path.name.isdigit() and len(path.name) >= 15 and any(path.iterdir()):
                found.append(path)
        except OSError:
            continue
    return found


def _prune_suite_runs(dry_run: bool) -> tuple[int, int]:
    """Suite runs land under `STATE_DIR/test/runs`.

    Keep the newest few per case, because a test that builds paths writes a run folder of its own and an age window
    alone let 62,000 of them accumulate."""
    run_root = project_cfg.TEMP_RUNS_DIR
    cases: dict[Path, list[Path]] = {}
    for run in run_folders(run_root):
        # a run sits under its case's outcome and a date. Grouping by the outcome bounds it across days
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
        # a date folder that lost its last run would otherwise stay behind as an empty level
        for folder in sorted(run_root.glob("*/*/*/*"), reverse=True):
            try:
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
            except OSError:
                continue
    return count, freed


def prune_scratch_files(cutoff: float, dry_run: bool) -> tuple[int, int]:
    """Loose files and folders in `STATE_DIR/temp`.

    A one-off probe or a staging copy leaves one there and no run folder owns it. The suite
    output root stays.
    """
    root = project_cfg.STATE_DIR / "temp"
    if not root.is_dir():
        return 0, 0
    keep = {"runs"}
    count = freed = 0
    for path in root.iterdir():
        if path.name in keep:
            continue
        try:
            if path.stat().st_mtime >= cutoff:
                continue
        except OSError:
            continue
        size = path_size(path)
        if not dry_run and not _remove(path):
            continue
        count += 1
        freed += size
    return count, freed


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
        for item in cache.rglob("*"):
            if not item.is_file() or item.stat().st_mtime >= cache_cutoff:
                continue
            freed += item.stat().st_size
            count += 1
            if not dry_run and not _remove(item):
                count -= 1
                freed -= item.stat().st_size
    return (count, freed)


def _prune_run_temps(cutoff: float, dry_run: bool) -> tuple[int, float]:
    """Staging folders inside old evidence runs.

    `temp/` holds run working copies (runtime DLLs staged for a probe, scratch inputs), never the
    report or logs a decision cites, so an aged run's temp tree is regenerable bulk.
    """
    count = 0
    freed = 0.0
    cutoff_ns = int(cutoff * 1e9)
    for root in (project_cfg.TEST_OUTPUT_DIR, project_cfg.BENCHMARK_OUTPUT_DIR):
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
    """Prune every regenerable tree this workspace writes, one line per owner that had work."""
    now = time.time()
    cutoff = now - days * 86400
    log_cutoff = now - log_days * 86400
    cache_cutoff = now - cache_days * 86400
    downloads = project_cfg.STATE_DIR / "downloads"
    steps: tuple[tuple[str, tuple[int, float]], ...] = (
        ("old run logs", prune("*.log", project_cfg.LOGS_DIR, log_cutoff, dry_run)),
        ("aborted download blobs", prune("*.incomplete", downloads, cutoff, dry_run)),
        ("stale download locks", prune("*.lock", downloads, cutoff, dry_run)),
        # the framework fills this model cache on demand, so its hashed folders are the unit and a
        #   re-download is the cost. The longer window keeps a repeated comparison warm
        ("old suite run folders", _prune_suite_runs(dry_run)),
        ("stray scratch files", prune_scratch_files(cutoff, dry_run)),
        ("old area logs", prune_log_areas(dry_run)),
        ("old gate runs", prune_review_logs(dry_run)),
        ("old gate reports", prune_review_reports(dry_run)),
        ("old launch scratch entries", prune_launch_cache(cache_cutoff, dry_run)),
        (
            "surplus launch extractions",
            prune_extractions(cfg.LAUNCH.temp_dir, dry_run, **_extraction_limits(clear_extractions)),
        ),
        ("old cache entries", prune_cache_root(cache_cutoff, dry_run)),
        ("stale graphify cache", _prune_graphify(cache_cutoff, dry_run)),
        ("stale run staging", _prune_run_temps(cutoff, dry_run)),
        ("old framework updates", prune_update_logs(dry_run)),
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
        help="Remove every launch extraction now, including one a young child may still own; stop the services first.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Report what would be removed.")
    parser.add_argument("--scratch", action="store_true", help="Only prune loose scratch files.")
    args = parser.parse_args()
    if args.scratch:
        count, freed = prune_scratch_files(time.time() - args.days * 86400, args.dry_run)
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
