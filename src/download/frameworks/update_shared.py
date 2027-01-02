"""Shared release/source operations and check-first update planning."""

import contextlib
import io
import json
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import TextIO

import requests

from src.config import project_config as project_cfg
from src.config.shared.adoption import version_key as version_key
from src.config.trash import archive_path as archive_path
from src.download.frameworks import github as github
from src.download.frameworks import update_types as cfg
from src.download.frameworks.update_install import is_release_archive as is_release_archive
from src.download.frameworks.update_install import locate_release_root as locate_release_root
from src.download.frameworks.update_install import replace_installation as replace_installation
from src.download.frameworks.update_install import selected_for_apply as selected_for_apply
from src.download.frameworks.update_install import stage_release_asset as stage_release_asset
from src.download.frameworks.update_install import staging_directory as staging_directory
from src.download.frameworks.update_install import staging_scope as staging_scope
from src.download.frameworks.update_install import stop_installation_processes as stop_installation_processes
from src.download.frameworks.update_install import stop_update_services as stop_update_services
from src.download.frameworks.update_install import update_tool as update_tool
from src.download.frameworks.update_model import ASSET_FALLBACKS as ASSET_FALLBACKS
from src.download.frameworks.update_model import ASSET_MARKER_NAME as ASSET_MARKER_NAME
from src.download.frameworks.update_model import EXPANDED_STATUSES as EXPANDED_STATUSES
from src.download.frameworks.update_model import EXTRA_HEADINGS as EXTRA_HEADINGS
from src.download.frameworks.update_model import INSTALLERS as INSTALLERS
from src.download.frameworks.update_model import MANAGED_HANDLERS as MANAGED_HANDLERS
from src.download.frameworks.update_model import MARKER_NAME as MARKER_NAME
from src.download.frameworks.update_model import POST_INSTALL_PENDING as POST_INSTALL_PENDING
from src.download.frameworks.update_model import POST_INSTALLERS as POST_INSTALLERS
from src.download.frameworks.update_model import RELEASE_INSTALLERS as RELEASE_INSTALLERS
from src.download.frameworks.update_model import RELEASE_NOTES as RELEASE_NOTES
from src.download.frameworks.update_model import RELEASE_RESOLVERS as RELEASE_RESOLVERS
from src.download.frameworks.update_model import SNAPSHOT_MODIFIERS as SNAPSHOT_MODIFIERS
from src.download.frameworks.update_model import SOURCE_AHEAD_CHECK as SOURCE_AHEAD_CHECK
from src.download.frameworks.update_model import SOURCE_DIRTY_CHECK as SOURCE_DIRTY_CHECK
from src.download.frameworks.update_model import SOURCE_PATCH_WRITER as SOURCE_PATCH_WRITER
from src.download.frameworks.update_model import STATUS_LABELS as STATUS_LABELS
from src.download.frameworks.update_model import TABLE_COLUMNS as TABLE_COLUMNS
from src.download.frameworks.update_model import VERSION_CACHE as VERSION_CACHE
from src.download.frameworks.update_model import Asset as Asset
from src.download.frameworks.update_model import ManagedHandler as ManagedHandler
from src.download.frameworks.update_model import Release as Release
from src.download.frameworks.update_model import ReleaseInstaller as ReleaseInstaller
from src.download.frameworks.update_model import UpdateError as UpdateError
from src.download.frameworks.update_model import UpdateHooks as UpdateHooks
from src.download.frameworks.update_model import UpdateSummary as UpdateSummary
from src.download.frameworks.update_model import check_output
from src.download.frameworks.update_model import command_runner as command_runner
from src.download.frameworks.update_model import json_fetcher as json_fetcher
from src.download.frameworks.update_model import tool_label as tool_label
from src.download.frameworks.update_release import _age_days as _age_days
from src.download.frameworks.update_release import aged_commit as aged_commit
from src.download.frameworks.update_release import branch_commits as branch_commits
from src.download.frameworks.update_release import decode_release as decode_release
from src.download.frameworks.update_release import download_asset as download_asset
from src.download.frameworks.update_release import get_local_version as get_local_version
from src.download.frameworks.update_release import get_release as get_release
from src.download.frameworks.update_release import matching_asset as matching_asset
from src.download.frameworks.update_release import raw_release_pages as raw_release_pages
from src.download.frameworks.update_release import release_asset as release_asset
from src.download.frameworks.update_release import release_pages as release_pages
from src.download.frameworks.update_release import release_too_young as release_too_young
from src.download.frameworks.update_release import report_local_changes as report_local_changes
from src.download.frameworks.update_release import report_rebuild as report_rebuild
from src.download.frameworks.update_release import report_source_build as report_source_build
from src.download.frameworks.update_release import select_release_assets as select_release_assets
from src.download.frameworks.update_release import within_cooldown as within_cooldown
from src.shared.tables import render_fields, render_grouped_table, render_table


def _clone_snapshot(
    tool: cfg.ToolSpec, commit: str, tmp_dir: Path, stem: str, *, hooks: UpdateHooks | None = None
) -> Path:
    """Shallow sparse git clone of one commit. folder snapshots keep only their upstream path."""
    destination = tmp_dir / f"{stem}-clone"
    run = command_runner(hooks)
    run(
        [
            "git",
            "clone",
            "--quiet",
            "--depth",
            "1",
            "--filter=blob:none",
            "--no-checkout",
            f"https://github.com/{tool.repo}.git",
            str(destination),
        ],
        check=True,
    )
    command = ["git", "-c", f"safe.directory={destination.as_posix()}", "-C", str(destination)]
    run([*command, "fetch", "--quiet", "--depth", "1", "origin", commit], check=True)
    if tool.source_path:
        run([*command, "sparse-checkout", "set", "--no-cone", tool.source_path], check=True)
    run([*command, "checkout", "--quiet", commit], check=True)
    return destination


def _stage_snapshot(
    tool: cfg.ToolSpec, dest_dir: Path, tmp_dir: Path, commit: str, *, hooks: UpdateHooks | None = None
) -> Path:
    """Clone the snapshot tree and stage only the configured upstream path."""
    staged = tmp_dir / dest_dir.name
    staged.mkdir()
    checkout = _clone_snapshot(tool, commit, tmp_dir, dest_dir.name, hooks=hooks)
    source = checkout / tool.source_path if tool.source_path else checkout
    if source.is_dir():
        shutil.copytree(source, staged, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git"))
    elif source.is_file():
        shutil.copy2(source, staged / source.name)
    else:
        raise UpdateError(f"{tool.name}: upstream path {tool.source_path or '/'} is missing at {commit}")
    return staged


def process_snapshot(
    tool: cfg.ToolSpec, dest_dir: Path, tmp_dir: Path, check_only: bool, *, hooks: UpdateHooks | None = None
) -> bool:
    entries = branch_commits(tool, hooks=hooks)
    commit = aged_commit(tool, entries)
    if commit is None:
        print(f"[INFO] {tool.name}: no commit at least {tool.cooldown_days}d old on {tool.branch}; deferred")
        return False
    marker = dest_dir / "SOURCE.json"
    if marker.exists():
        marker_payload = json.loads(marker.read_text(encoding="utf-8"))
        if not isinstance(marker_payload, dict):
            raise UpdateError(f"{tool.name}: installed marker is not a JSON object")
        local = marker_payload["commit"]
    else:
        local = None
    fields = [("Local commit", local or "NOT INSTALLED"), ("Upstream commit", str(entries[0]["sha"]))]
    if commit != str(entries[0]["sha"]):
        fields.append(("Cooldown target", commit))
    print(render_fields(tuple(fields)))
    if local == commit:
        print("[INFO] Status: UP TO DATE")
        return False
    print("[INFO] Status: UPDATE AVAILABLE")
    if check_only:
        return True
    staged = _stage_snapshot(tool, dest_dir, tmp_dir, commit, hooks=hooks)
    modifier = SNAPSHOT_MODIFIERS.get(tool.name)
    changes = modifier(staged) if modifier else []
    metadata = {
        "repository": f"https://github.com/{tool.repo}",
        "commit": commit,
        "upstream_path": tool.source_path,
        "local_changes": changes,
    }
    (staged / "SOURCE.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    if hooks is not None and hooks.replace is not None:
        hooks.replace(staged, dest_dir)
    else:
        replace_installation(staged, dest_dir)
    print("[INFO] Status: UPDATED")
    return True


def snapshot_source_patches(
    tool: cfg.ToolSpec, dest_dir: Path, local: str, latest: str, status: str, *, hooks: UpdateHooks | None = None
) -> Path:
    if SOURCE_PATCH_WRITER is None:
        raise UpdateError("No source patch writer is registered")
    if hooks is not None and hooks.snapshot is not None:
        return hooks.snapshot(tool, dest_dir, local, latest, status)
    return SOURCE_PATCH_WRITER(tool, dest_dir, local, latest, status, hooks=hooks)


def source_ahead(command: list[str], branch: str, *, hooks: UpdateHooks | None = None) -> bool:
    """Local commits on top of upstream make a --ff-only pull impossible."""
    run = command_runner(hooks)
    result = run(
        [*command, "rev-list", "--count", f"origin/{branch}..HEAD"], capture_output=True, text=True, check=False
    )
    count = result.stdout.strip()
    return result.returncode == 0 and count.isdigit() and int(count) > 0


def source_tree_dirty(command: list[str], *, hooks: UpdateHooks | None = None) -> bool:
    """Tracked local edits block a fast-forward. Untracked build output does not."""
    run = command_runner(hooks)
    status = run(
        [*command, "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True, check=False
    )
    return bool(status.stdout.strip())


def _head_commit(dest_dir: Path, *, hooks: UpdateHooks | None = None) -> str:
    run = check_output(hooks)
    return run(["git", "-C", str(dest_dir), "rev-parse", "HEAD"], text=True).strip()


def _clone_source(
    tool: cfg.ToolSpec, dest_dir: Path, *, hooks: UpdateHooks | None = None, target: str | None = None
) -> str:
    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    run = command_runner(hooks)
    run(
        [
            "git",
            "clone",
            "--quiet",
            "--depth",
            "1",
            "--branch",
            tool.branch,
            f"https://github.com/{tool.repo}.git",
            str(dest_dir),
        ],
        check=True,
    )
    if target and _head_commit(dest_dir, hooks=hooks) != target:
        command = ["git", "-c", f"safe.directory={dest_dir.as_posix()}", "-C", str(dest_dir)]
        run([*command, "fetch", "--quiet", "--unshallow", "origin", tool.branch], check=True)
        run([*command, "checkout", "--quiet", "-B", tool.branch, target], check=True)
    print("[INFO] Status: SOURCE INSTALLED (not compiled)")
    return _head_commit(dest_dir, hooks=hooks)


def _install_missing_source(
    tool: cfg.ToolSpec,
    dest_dir: Path,
    summary: UpdateSummary | None,
    check_only: bool,
    latest: str,
    *,
    hooks: UpdateHooks | None = None,
    target: str | None = None,
) -> str:
    if summary is not None:
        summary.record(tool, "available", "source missing")
    print(render_fields((("Local commit", "SOURCE MISSING"), ("Upstream commit", latest))))
    return latest if check_only else _clone_source(tool, dest_dir, hooks=hooks, target=target)


def _checkout_ahead(
    tool: cfg.ToolSpec, command: list[str], dest_dir: Path, *, hooks: UpdateHooks | None = None
) -> bool:
    """Check whether local commits above upstream block a --ff-only pull."""
    check = SOURCE_AHEAD_CHECK if hooks is None or hooks.source_ahead is None else hooks.source_ahead
    if check and check(tool, dest_dir, hooks=hooks):
        return True
    return source_ahead(command, tool.branch, hooks=hooks)


def _git_or_raise(command: list[str], args: list[str], *, hooks: UpdateHooks | None = None) -> None:
    """Run one git command through the runner, surfacing its stderr and failure like a pull does."""
    result = command_runner(hooks)([*command, *args], capture_output=True, text=True, check=False)
    stderr = result.stderr if isinstance(result.stderr, str) else ""
    for line in without_submodule_noise(stderr).splitlines():
        print(line, file=sys.stderr)
    if isinstance(result.returncode, int) and result.returncode:
        raise subprocess.CalledProcessError(result.returncode, result.args, result.stdout, result.stderr)


def _pull(command: list[str], branch: str, options: tuple[str, ...] = (), *, hooks: UpdateHooks | None = None) -> None:
    _git_or_raise(command, ["pull", "--quiet", *options, "origin", branch], hooks=hooks)


def _checkout_target(command: list[str], branch: str, target: str, *, hooks: UpdateHooks | None = None) -> None:
    """Land the branch on the aged commit after a pull to branch head fetched its history."""
    if not target:
        return
    run = command_runner(hooks)
    present = run([*command, "cat-file", "-e", f"{target}^{{commit}}"], capture_output=True, check=False)
    if present.returncode != 0:
        fetched = run([*command, "fetch", "--quiet", "origin", target], capture_output=True, text=True, check=False)
        if fetched.returncode != 0:
            _git_or_raise(command, ["fetch", "--quiet", "--unshallow", "origin", branch], hooks=hooks)
    _git_or_raise(command, ["checkout", "--quiet", "-B", branch, target], hooks=hooks)


SUBMODULE_NOISE = "multiple configurations found for 'submodule."


def without_submodule_noise(text: str) -> str:
    """Drop git's duplicate-`.gitmodules` warnings, which describe the upstream checkout rather than ours."""
    return "\n".join(line for line in text.splitlines() if SUBMODULE_NOISE not in line)


def _fast_forward(
    tool: cfg.ToolSpec,
    command: list[str],
    summary: UpdateSummary | None,
    check_only: bool,
    *,
    hooks: UpdateHooks | None = None,
    target: str = "",
) -> None:
    """clean checkout: fast-forward is safe, but the binary stays stale until.

    someone recompiles, so this is not
    reported as a finished update.
    """
    if tool.rebuild_required:
        report_source_build(tool, summary)
        if not check_only:
            _pull(command, tool.branch, ("--ff-only",), hooks=hooks)
            _checkout_target(command, tool.branch, target, hooks=hooks)
            print("[INFO] Status: SOURCE UPDATED; BUILD REQUIRED")
        return
    if summary is not None:
        summary.record(tool, "available")
    print("[INFO] Status: UPDATE AVAILABLE")
    if not check_only:
        _pull(command, tool.branch, ("--ff-only",), hooks=hooks)
        _checkout_target(command, tool.branch, target, hooks=hooks)
        print("[INFO] Status: UPDATED")


def _dirty_result(
    tool: cfg.ToolSpec,
    dest_dir: Path,
    local: str,
    latest: str,
    check_only: bool,
    summary: UpdateSummary | None,
    hooks: UpdateHooks | None,
) -> tuple[bool, bool]:
    """Whether a registered dirty check blocks, and whether it handled the checkout check."""
    dirty_check = SOURCE_DIRTY_CHECK if hooks is None or hooks.source_dirty is None else hooks.source_dirty
    if dirty_check is None:
        return False, False
    result = dirty_check(tool, dest_dir, local, latest, check_only, summary, hooks=hooks)
    return result is True, result is False


def _apply_behind(
    tool: cfg.ToolSpec,
    command: list[str],
    dest_dir: Path,
    summary: UpdateSummary | None,
    check_only: bool,
    ahead: bool,
    *,
    hooks: UpdateHooks | None = None,
    target: str = "",
    dirty_checked: bool = False,
) -> None:
    """Report, and where it is safe, move a checkout that is behind upstream."""
    if tool.manual_merge or ahead:
        report_rebuild(tool, summary)
        return
    if not dirty_checked and source_tree_dirty(command, hooks=hooks):
        report_local_changes(tool, summary)
        return
    _fast_forward(tool, command, summary, check_only, hooks=hooks, target=target)


def process_source(
    tool: cfg.ToolSpec,
    dest_dir: Path,
    check_only: bool,
    summary: UpdateSummary | None = None,
    *,
    hooks: UpdateHooks | None = None,
) -> str:
    try:
        entries = branch_commits(tool, hooks=hooks)
    except requests.HTTPError as error:
        if error.response is not None and error.response.status_code == 404:
            raise UpdateError(
                f"Upstream unavailable: {tool.repo}, branch {tool.branch} (HTTP 404). "
                "Check whether the repository/branch moved or requires access; local installation is preserved."
            ) from error
        raise
    latest = str(entries[0]["sha"])
    target = aged_commit(tool, entries)
    if not dest_dir.exists():
        return _install_missing_source(tool, dest_dir, summary, check_only, latest, hooks=hooks, target=target)
    command = ["git", "-c", f"safe.directory={dest_dir.as_posix()}", "-C", str(dest_dir)]
    run = command_runner(hooks)
    local = run([*command, "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
    print(render_fields((("Local commit", local.stdout.strip()), ("Upstream commit", latest))))
    blocked, dirty_checked = _dirty_result(tool, dest_dir, local.stdout.strip(), latest, check_only, summary, hooks)
    if blocked:
        return local.stdout.strip()
    if target is None:
        if summary is not None:
            summary.record(tool, "current")
        print(f"[INFO] {tool.name}: no commit at least {tool.cooldown_days}d old on {tool.branch}; deferred")
        return local.stdout.strip()
    contains = run([*command, "merge-base", "--is-ancestor", target, "HEAD"], capture_output=True)
    if contains.returncode == 0:
        if summary is not None:
            summary.record(tool, "current")
        print("[INFO] Status: SOURCE UP TO DATE")
    elif contains.returncode in (1, 128):
        ahead = _checkout_ahead(tool, command, dest_dir, hooks=hooks)
        _apply_behind(
            tool, command, dest_dir, summary, check_only, ahead, hooks=hooks, target=target, dirty_checked=dirty_checked
        )
    else:
        raise UpdateError(contains.stderr.decode("utf-8", errors="replace"))
    return _head_commit(dest_dir, hooks=hooks)


def installed_release_asset(tool: cfg.ToolSpec, dest_dir: Path) -> str | None:
    marker = dest_dir / ASSET_MARKER_NAME
    if marker.exists():
        return marker.read_text(encoding="utf-8").strip()
    fallback = ASSET_FALLBACKS.get(tool.name)
    return fallback(dest_dir) if fallback else None


def process_managed_tool(
    tool: cfg.ToolSpec,
    dest_dir: Path,
    tmp_dir: Path,
    check_only: bool,
    summary: UpdateSummary | None,
    *,
    hooks: UpdateHooks | None = None,
) -> bool:
    if handler := MANAGED_HANDLERS.get(tool.release_type):
        handler(tool, dest_dir, tmp_dir, check_only, summary)
        return True
    if tool.release_type == cfg.ReleaseType.SOURCE:
        process_source(tool, dest_dir, check_only, summary=summary, hooks=hooks)
        return True
    if tool.release_type == cfg.ReleaseType.SNAPSHOT:
        needed = process_snapshot(tool, dest_dir, tmp_dir, check_only, hooks=hooks)
        if summary is not None:
            summary.record(tool, "available" if needed else "current")
        return True
    return False


def _needs_update(tool: cfg.ToolSpec, release: Release, asset: Asset, dest_dir: Path, exe: Path) -> bool:
    """Compare against the release timestamp recorded at install time.

    not the exe's mtime (zip extraction can
    preserve old file dates).
    """
    remote_stamp = release["published_at"]
    if tool.marker_version or tool.release_type in (cfg.ReleaseType.DATE, cfg.ReleaseType.WHEEL, cfg.ReleaseType.SDK):
        marker = dest_dir / MARKER_NAME
        local_stamp = marker.read_text().strip() if marker.exists() else None
        local_asset = installed_release_asset(tool, dest_dir)
        print(f"[INFO] Local release : {local_stamp or 'UNKNOWN'}")
        print(f"[INFO] Latest release: {remote_stamp}")
        if local_asset:
            print(f"[INFO] Local asset   : {local_asset}")
        needed = (
            not exe.exists()
            or local_stamp != remote_stamp
            or (local_asset is not None and local_asset != asset["name"])
        )
        if needed and local_stamp is not None and local_stamp != remote_stamp:
            local_age, remote_age = _age_days(local_stamp), _age_days(remote_stamp)
            if local_age is not None and remote_age is not None and remote_age > local_age:
                print("[INFO] Local release is newer than the aged release; keeping local")
                return False
        return needed and not release_too_young(tool, remote_stamp)
    local_version = get_local_version(tool, exe)
    latest_version = release["tag_name"]
    print(render_fields((("Local version", local_version or "not installed"), ("Latest version", latest_version))))
    if local_version and local_version != latest_version:
        local_key, latest_key = version_key(local_version), version_key(latest_version)
        if local_key is not None and latest_key is not None and local_key > latest_key:
            print(f"[INFO] Local version {local_version} is newer than {latest_version}; keeping local")
            return False
    return bool(not local_version or local_version != latest_version) and not release_too_young(tool, remote_stamp)


def _install_release(tool: cfg.ToolSpec, asset: Asset, dest_dir: Path, tmp_dir: Path, release: Release) -> None:
    print("[INFO] Status: UPDATING")
    installer = INSTALLERS.get(tool.name) or RELEASE_INSTALLERS.get(tool.release_type, update_tool)
    installer(asset, dest_dir, tmp_dir, tool.exe)
    if tool.marker_version or tool.release_type in (cfg.ReleaseType.DATE, cfg.ReleaseType.WHEEL, cfg.ReleaseType.SDK):
        (dest_dir / MARKER_NAME).write_text(release["published_at"])
        (dest_dir / ASSET_MARKER_NAME).write_text(asset["name"], encoding="utf-8")
    print("[INFO] Status: UPDATED")


def _release_for_tool(tool: cfg.ToolSpec, hooks: UpdateHooks | None) -> tuple[Release, Asset]:
    if hooks is not None and hooks.get_release is not None:
        return hooks.get_release(tool)
    if resolver := RELEASE_RESOLVERS.get(tool.name):
        return resolver(tool, hooks)
    return get_release(tool, hooks=hooks)


def process_tool(
    tool: cfg.ToolSpec,
    tmp_dir: Path,
    check_only: bool,
    summary: UpdateSummary | None = None,
    *,
    hooks: UpdateHooks | None = None,
) -> bool:
    """a deferred entry is parked on purpose, so it names why instead of reading as absent.

    expected per-tool failures may continue. Keep
    the captured reason visible
    """
    dest_dir = project_cfg.framework_install_dir(tool.name) / tool.install_subdir
    exe = dest_dir / tool.exe
    label = tool_label(tool)
    print(f"\n=== {label} ===")

    try:
        if not tool.in_use:
            print(
                f"Status: DEFERRED (skipped): {tool.deferred_reason}"
                if tool.deferred_reason
                else "Status: NOT CURRENTLY IN USE (skipped)"
            )
            return True
        if process_managed_tool(tool, dest_dir, tmp_dir, check_only, summary, hooks=hooks):
            return True

        release, asset = _release_for_tool(tool, hooks)
        print(f"[INFO] Latest: {release['tag_name']}")
        print(f"[INFO] Asset : {asset['name']}")
        if note := RELEASE_NOTES.get(tool.name):
            note(release)

        needs_update = _needs_update(tool, release, asset, dest_dir, exe)
        if summary is not None:
            summary.record(tool, "available" if needs_update else "current")
        if not needs_update:
            print("[INFO] Status: UP TO DATE")
            return True
        print("[INFO] Status: UPDATE AVAILABLE")
        if not check_only:
            _install_release(tool, asset, dest_dir, tmp_dir, release)
        return True

    except UpdateError as error:
        print(f"[FAIL] Status: FAILED; {error}")
        return False
    except subprocess.SubprocessError as error:
        print(f"[FAIL] Status: FAILED; {error}")
        return False
    except (requests.RequestException, OSError):
        traceback.print_exc()
        return False


def print_progress(label: str, index: int, total: int, name: str) -> None:
    """One rewritten line in a terminal, one line per item when piped. Never a line per file."""
    filled = 20 * index // total
    bar = f"[{'#' * filled}{'-' * (20 - filled)}]"
    if sys.stdout.isatty():
        print(f"\r{label} {bar} {index}/{total} {name:<60}", end="", flush=True)
        return
    print(f"[PROGRESS] {label} {bar} {index}/{total} {name}", flush=True)


def end_progress() -> None:
    if sys.stdout.isatty():
        print()


def check_tools(tools: list[cfg.ToolSpec], folder: Path, summary: UpdateSummary, log: TextIO, *, process=None) -> None:
    run_tool = process_tool if process is None else process
    total = len(tools)
    for index, tool in enumerate(tools, 1):
        print_progress("frameworks", index, total, tool.name)
        captured = io.StringIO()
        started = time.perf_counter()
        try:
            with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
                success = run_tool(tool, folder, True, summary=summary)
        finally:
            if summary is not None:
                summary.time(tool, "check", started)
            log.write(captured.getvalue())
            log.flush()
        if not success:
            summary.discard(tool)
            summary.record(tool, "failures")
    if tools and sys.stdout.isatty():
        end_progress()


def save_pending_patches(summary: UpdateSummary, log: TextIO, *, hooks: UpdateHooks | None = None) -> bool:
    failed = []
    run = command_runner(hooks)
    snapshot = snapshot_source_patches if hooks is None or hooks.snapshot is None else hooks.snapshot
    if summary.patch_sources:
        print("\n=== LOCAL PATCH BACKUPS ===")
    for tool, directory, latest in summary.patch_sources:
        command = ["git", "-c", f"safe.directory={directory.as_posix()}", "-C", str(directory)]
        try:
            local = run([*command, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
            dirty = run([*command, "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
            if dirty.strip():
                path = snapshot(tool, directory, local, latest, dirty)
                print(f"[INFO] - {tool.name}: {path}")
        except (OSError, subprocess.SubprocessError) as error:
            failed.append(tool.name)
            log.write(f"Patch backup failed: {tool.name}: {error}\n")
    if failed:
        print("\n=== PATCH BACKUP FAILED ===")
        print(render_table([[name] for name in failed], ("failed",)))
    return bool(failed)


def apply_updates(
    tools: list[cfg.ToolSpec], folder: Path, summary: UpdateSummary, log: TextIO, *, process=None
) -> bool:
    selected = selected_for_apply(tools, summary)
    if not selected:
        return False
    if stop_update_services(selected, summary, log):
        print("[FAIL] updates not started: services unstopped")
        return True
    print("\n=== APPLYING UPDATES ===")
    updated, failed = [], []
    for index, tool in enumerate(selected, 1):
        print_progress("apply", index, len(selected), tool_label(tool))
        started = time.perf_counter()
        success = apply_one_update(tool, folder, log, process=process)
        summary.time(tool, "update", started)
        (updated if success else failed).append(tool_label(tool))
    end_progress()
    builds = [tool_label(tool) for tool in selected if tool.rebuild_required and tool_label(tool) in updated]
    ready = [name for name in updated if name not in builds]
    present = [
        (title, [[name] for name in names]) for title, names in (("UPDATED", ready), ("UPDATE FAILED", failed)) if names
    ]
    if present:
        print("\n" + render_grouped_table(present, ("tool",)))
    if builds:
        print("\n=== BUILD REQUIRED ===")
        print(
            render_table(
                [[name, "source updated; recompile before it is used again"] for name in builds], ("tool", "finding")
            )
        )
        print(f"\n[INFO] Build: {project_cfg.BUILD_FRAMEWORKS_BATCH} --build")
    return bool(failed)


def apply_one_update(tool: cfg.ToolSpec, folder: Path, log: TextIO, *, process=None) -> bool:
    run_tool = process_tool if process is None else process
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            success = run_tool(tool, folder, False)
            if success:
                success = run_post_install(tool)
    finally:
        log.write(captured.getvalue())
        log.flush()
    return success


def run_post_install(tool: cfg.ToolSpec) -> bool:
    post_install = POST_INSTALLERS.get(tool.name)
    if post_install is None:
        return True
    try:
        post_install(tool)
    except (UpdateError, OSError, subprocess.SubprocessError, RuntimeError) as error:
        print(f"[FAIL] Status: POST-INSTALL FAILED; {error}")
        return False
    return True
