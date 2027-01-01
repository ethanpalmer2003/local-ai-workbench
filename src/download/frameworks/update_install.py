"""Installation staging, replacement and process stopping for framework updates."""

import contextlib
import os
import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TextIO

import psutil

from src.config import project_config as project_cfg
from src.config.trash import archive_path
from src.download.frameworks import update_types as cfg
from src.download.frameworks.update_model import (
    POST_INSTALL_PENDING,
    POST_INSTALLERS,
    Asset,
    UpdateError,
    UpdateHooks,
    UpdateSummary,
    tool_label,
)
from src.download.frameworks.update_release import download_asset


def staging_directory(parent: Path, prefix: str = "") -> Path:
    """Create a scratch directory that inherits `parent`'s permissions.

    `tempfile.mkdtemp` uses mode 0700, and on Windows that DACL denies the
    restricted token a sandboxed run holds, so nested writes and cleanup fail.
    """
    folder = Path(parent) / f"{prefix}{time.time_ns()}"
    folder.mkdir(parents=True)
    return folder


@contextlib.contextmanager
def staging_scope(parent: Path, prefix: str = "") -> Iterator[Path]:
    folder = staging_directory(parent, prefix)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tar.bz2", ".tar.xz", ".tar")


def is_release_archive(path: Path) -> bool:
    """Whether a downloaded release asset is an archive rather than a standalone binary."""
    return path.name.endswith(ARCHIVE_SUFFIXES)


def stage_release_asset(
    asset: Asset, temporary: Path, *, hooks: UpdateHooks | None = None, prefix: str = "release-", exe_name: str = ""
) -> tuple[Path, Path]:
    """Download one GitHub release asset and unpack or place it in a fresh staging folder."""
    downloaded = download_asset(asset, temporary, hooks=hooks)
    staged = staging_directory(temporary, prefix=prefix)
    if is_release_archive(downloaded):
        shutil.unpack_archive(str(downloaded), str(staged))
    elif exe_name:
        target = staged / exe_name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(downloaded, target)
    return staged, downloaded


def locate_release_root(staged: Path, exe_name: str) -> Path:
    """The folder that holds exe_name after unpacking, unwrapping a single archive root."""
    if (staged / exe_name).is_file():
        return staged
    suffix = Path(exe_name)
    matches = [
        path
        for path in staged.rglob(suffix.name)
        if path.is_file() and path.relative_to(staged).as_posix().endswith(exe_name)
    ]
    if len(matches) == 1:
        return matches[0].parents[len(suffix.parts) - 1]
    raise UpdateError(f"Downloaded release is missing {exe_name}")


def update_tool(
    asset: Asset,
    dest_dir: Path,
    tmp_dir: Path,
    exe_name: str,
    *,
    hooks: UpdateHooks | None = None,
    frameworks_dir: Path | None = None,
    base_dir: Path | None = None,
) -> None:
    """Keep versioned standalone executables/installers at their catalog filename."""
    root = project_cfg.FRAMEWORKS_DIR if frameworks_dir is None else frameworks_dir
    dest_dir = dest_dir.resolve()
    dest_dir.relative_to(root.resolve())
    staged, _downloaded = stage_release_asset(
        asset, tmp_dir, hooks=hooks, prefix=dest_dir.name + "-", exe_name=exe_name
    )
    staged = locate_release_root(staged, exe_name)
    if hooks is not None and hooks.replace is not None:
        hooks.replace(staged, dest_dir)
    elif frameworks_dir is None and base_dir is None:
        replace_installation(staged, dest_dir)
    else:
        replace_installation(staged, dest_dir, frameworks_dir=frameworks_dir, base_dir=base_dir)


def replace_installation(
    staged: Path,
    dest_dir: Path,
    *,
    frameworks_dir: Path | None = None,
    base_dir: Path | None = None,
    hooks: UpdateHooks | None = None,
) -> None:
    """new files inherit installation permissions instead of cache integrity labels.

    the previous install is in trash. Put it back
    rather than leave a half-copied one
    """
    root = project_cfg.FRAMEWORKS_DIR if frameworks_dir is None else frameworks_dir
    dest_dir = dest_dir.resolve()
    dest_dir.relative_to(root.resolve())
    stop = stop_installation_processes if hooks is None or hooks.stop_installation is None else hooks.stop_installation
    archive = archive_path if hooks is None or hooks.archive is None else hooks.archive
    copy = shutil.copytree if hooks is None or hooks.copy_tree is None else hooks.copy_tree
    stop(dest_dir)
    if not dest_dir.exists():
        archived = None
    elif (hooks is not None and hooks.archive is not None) or base_dir is None:
        archived = archive(dest_dir, root)
    else:
        archived = archive(dest_dir, root, base_dir=base_dir)
    try:
        copy(staged, dest_dir)
    except OSError:
        shutil.rmtree(dest_dir, ignore_errors=True)
        if archived is not None:
            shutil.move(str(archived), str(dest_dir))
            print(f"[RESTORE] {dest_dir} restored after a failed copy")
        raise


def _runs_from(value: str, target: str) -> bool:
    """True when one command-line value names the installation, as a path or as --x=VALUE."""
    target_prefix = target.rstrip("\\")
    raw = os.path.normcase(str(value).strip('"').replace("/", "\\"))
    occurrence = raw.find(target_prefix)
    if occurrence >= 0:
        suffix = raw[occurrence + len(target_prefix) :]
        if not suffix or suffix.startswith(("\\", "=")):
            return True
    try:
        candidate = os.path.normcase(os.path.abspath(str(value).strip('"')))
        return os.path.commonpath((target, candidate)) == target
    except ValueError:
        return False


def _matching_processes(target: str) -> list[psutil.Process]:
    matches: list[psutil.Process] = []
    for process in psutil.process_iter(["name", "exe", "cmdline"]):
        info = process.info
        values = [info.get("exe"), *(str(argument) for argument in (info.get("cmdline") or []))]
        if any(_runs_from(value, target) for value in values if value):
            matches.append(process)
    return matches


def _process_tree(matches: list[psutil.Process]) -> dict[int, psutil.Process]:
    tree: dict[int, psutil.Process] = {}
    for process in matches:
        try:
            for child in process.children(recursive=True):
                tree[child.pid] = child
            tree[process.pid] = process
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied as error:
            raise UpdateError(f"Cannot inspect child processes of PID {process.pid}: {error}") from error
    return tree


def _terminate_processes(processes: list[psutil.Process], dest_dir: Path) -> None:
    for process in reversed(processes):
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied as error:
            raise UpdateError(f"Cannot stop process PID {process.pid}; update was not started: {error}") from error
    _, alive = psutil.wait_procs(processes, timeout=10)
    for process in alive:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied as error:
            raise UpdateError(f"Cannot kill process PID {process.pid}; update was not started: {error}") from error
    _, alive = psutil.wait_procs(alive, timeout=5)
    if alive:
        remaining = ", ".join(f"PID {process.pid}" for process in alive)
        raise UpdateError(f"Services are still running from {dest_dir}: {remaining}; update was not started")


def stop_installation_processes(dest_dir: Path) -> list[int]:
    """Stop processes running from or launched with paths inside an installation.

    Stop child processes as well, so a launcher cannot leave a backend alive.
    """
    target = os.path.normcase(os.path.abspath(dest_dir))
    matches = _matching_processes(target)
    if not matches:
        return []
    tree = _process_tree(matches)
    _terminate_processes(list(tree.values()), dest_dir)
    stopped = sorted(tree)
    print(f"[INFO] Stopped {len(stopped)} process(es) for {dest_dir}: {', '.join(map(str, stopped))}")
    return stopped


def stop_update_services(
    tools: list[cfg.ToolSpec], summary: UpdateSummary, log: TextIO | None = None, extra_names: tuple[str, ...] = ()
) -> bool:
    """Quiesce only installations whose check found an update to apply."""
    selected = selected_for_apply(tools, summary)
    destinations = {(project_cfg.framework_install_dir(tool.name) / tool.install_subdir).resolve() for tool in selected}
    destinations.update(project_cfg.framework_install_dir(name).resolve() for name in extra_names)
    failed = False
    for destination in destinations:
        try:
            stop_installation_processes(destination)
        except (UpdateError, OSError) as error:
            failed = True
            print(f"[FAIL] Could not stop services for {destination}: {error}")
            if log is not None:
                log.write(f"Service shutdown failed for {destination}: {error}\n")
                log.flush()
    return failed


def selected_for_apply(tools: list[cfg.ToolSpec], summary: UpdateSummary) -> list[cfg.ToolSpec]:
    """Tools with a found update, plus post-install steps that still have work to do."""
    return [
        tool
        for tool in tools
        if tool_label(tool) in summary.apply_keys
        or (tool.name in POST_INSTALLERS and POST_INSTALL_PENDING.get(tool.name, lambda _tool: False)(tool))
    ]
