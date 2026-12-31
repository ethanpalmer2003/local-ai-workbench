"""Shared release/source operations and check-first update planning."""

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NotRequired, TextIO, TypedDict

import psutil
import requests

from scripts.config import project_config as project_cfg
from scripts.config.shared import framework_taxonomy as taxonomy
from scripts.config.trash import archive_path
from scripts.download.frameworks import github
from scripts.download.frameworks import update_types as cfg
from scripts.shared.tables import render_fields, render_grouped_table, render_table

__all__ = [
    "aged_commit",
    "apply_one_update",
    "apply_updates",
    "branch_commits",
    "check_tools",
    "command_runner",
    "decode_release",
    "download_asset",
    "end_progress",
    "get_local_version",
    "get_release",
    "installed_release_asset",
    "json_fetcher",
    "print_progress",
    "process_managed_tool",
    "process_snapshot",
    "process_source",
    "process_tool",
    "release_too_young",
    "replace_installation",
    "report_local_changes",
    "report_rebuild",
    "report_source_build",
    "run_post_install",
    "save_pending_patches",
    "selected_for_apply",
    "snapshot_source_patches",
    "source_ahead",
    "source_tree_dirty",
    "staging_directory",
    "staging_scope",
    "stop_installation_processes",
    "stop_update_services",
    "tool_label",
    "update_tool",
    "without_submodule_noise",
]

MARKER_NAME = ".release_published_at"
ASSET_MARKER_NAME = ".release_asset"
VERSION_CACHE = project_cfg.component("shared").cache_dir / "framework_versions.json"
EXTRA_HEADINGS = (*taxonomy.EXTRA_GROUPS, ("broken", "Broken but updating"))
EXPANDED_STATUSES = ("CHECK FAILED", "SKIPPED BY OPTION")
STATUS_LABELS = {
    "CHECK FAILED": "check failed",
    "UPDATE AVAILABLE": "update available",
    "SOURCE UPDATE AVAILABLE; BUILD REQUIRED": "build required",
    "UPSTREAM CHANGED; MANUAL MERGE/REBUILD REQUIRED": "manual merge/rebuild",
    "APP UPDATE REQUIRED": "update in its app",
    "PI PACKAGE SYNC REQUIRED": "package sync",
    "UP TO DATE": "-",
    "SKIPPED BY OPTION": "skipped",
}
TABLE_COLUMNS = ("tool", "source", "status", "detail")


@dataclass(frozen=True)
class UpdateHooks:
    """Collaborators a test can inject without patching module globals."""

    get_json: Callable[..., Any] | None = None
    http_get: Callable[..., Any] | None = None
    run: Callable[..., Any] | None = None
    check_output: Callable[..., Any] | None = None
    snapshot: Callable[..., Path] | None = None
    source_dirty: Callable[..., bool] | None = None
    source_ahead: Callable[..., bool] | None = None
    replace: Callable[..., None] | None = None
    checkout_drift: Callable[..., Any] | None = None
    stop_installation: Callable[..., Any] | None = None
    archive: Callable[..., Any] | None = None
    copy_tree: Callable[..., Any] | None = None
    installed_version: Callable[..., str | None] | None = None
    app_running: Callable[..., bool] | None = None
    stop_application: Callable[..., None] | None = None
    download_installer: Callable[..., Path] | None = None
    install_package: Callable[..., None] | None = None
    which: Callable[..., str | None] | None = None
    state_dir: Path | None = None
    version_cache: Path | None = None
    get_release: Callable[..., Any] | None = None


def json_fetcher(hooks: UpdateHooks | None) -> Callable[..., Any]:
    return github.get_json if hooks is None or hooks.get_json is None else hooks.get_json


def command_runner(hooks: UpdateHooks | None) -> Callable[..., Any]:
    return subprocess.run if hooks is None or hooks.run is None else hooks.run


def _check_output(hooks: UpdateHooks | None) -> Callable[..., Any]:
    return subprocess.check_output if hooks is None or hooks.check_output is None else hooks.check_output


class Asset(TypedDict):
    name: str
    browser_download_url: str
    size: NotRequired[int]
    digest: NotRequired[str | None]


class Release(TypedDict):
    assets: list[Asset]
    tag_name: str
    published_at: str
    prerelease: bool
    body: NotRequired[str | None]


class UpdateError(Exception):
    pass


def tool_label(tool: cfg.ToolSpec) -> str:
    return f"{tool.name} ({tool.package})" if tool.package else tool.name


@dataclass
class UpdateSummary:
    current: list[str] = field(default_factory=list)
    available: list[str] = field(default_factory=list)
    package_sync: list[str] = field(default_factory=list)
    manual_rebuild: list[str] = field(default_factory=list)
    source_build: list[str] = field(default_factory=list)
    app_update: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    apply_keys: set[str] = field(default_factory=set)
    patch_sources: list[tuple[cfg.ToolSpec, Path, str]] = field(default_factory=list)
    group_members: dict[str, tuple[str, ...]] = field(default_factory=dict)
    overrides: dict[str, str] = field(default_factory=dict)
    kinds: dict[str, str] = field(default_factory=dict)
    group_keys: dict[str, str] = field(default_factory=dict)
    timings: dict[str, dict[str, float]] = field(default_factory=dict)

    def time(self, tool: cfg.ToolSpec, phase: str, started: float) -> None:
        """Record one phase's wall time, so a run can show where its minutes went."""
        self.timings.setdefault(tool_label(tool), {})[phase] = time.perf_counter() - started

    def print_timings(self) -> None:
        """Per-tool check and update seconds. A phase that never ran shows a dash."""
        if not self.timings:
            return
        rows = []
        for label in sorted(self.timings):
            values = self.timings[label]
            rows.append(
                (
                    label,
                    f"{values['check']:.1f} s" if "check" in values else "-",
                    f"{values['update']:.1f} s" if "update" in values else "-",
                )
            )
        check = sum(values.get("check", 0.0) for values in self.timings.values())
        update = sum(values.get("update", 0.0) for values in self.timings.values())
        if len(self.timings) > 1:
            rows.append(("total", f"{check:.1f} s", f"{update:.1f} s"))
        print("\n=== TIMINGS ===")
        print(render_table(rows, ("tool", "check", "update")))

    def groups(self) -> tuple[tuple[str, list[str]], ...]:
        """actionable rows first, so a reader sees what changes before what is already current."""
        return (
            ("UPDATE AVAILABLE", self.available),
            ("PI PACKAGE SYNC REQUIRED", self.package_sync),
            ("UPSTREAM CHANGED; MANUAL MERGE/REBUILD REQUIRED", self.manual_rebuild),
            ("SOURCE UPDATE AVAILABLE; BUILD REQUIRED", self.source_build),
            ("APP UPDATE REQUIRED", self.app_update),
            ("UP TO DATE", self.current),
            ("CHECK FAILED", self.failures),
            ("SKIPPED BY OPTION", self.skipped),
        )

    def record(self, tool: cfg.ToolSpec, group: str, detail: str = "", actionable: bool = False) -> None:
        """one line per component: pi packages, command-code CLI and desktop, Strata parts."""
        label = tool_label(tool)
        self.group_members[label] = taxonomy.tool_groups(tool.name)
        self.kinds[label] = cfg.update_kind(tool)
        self.group_keys[label] = tool.group or tool.name
        getattr(self, group).append(label + (f" :: {detail}" if detail else ""))
        if group == "available" or actionable:
            self.apply_keys.add(label)

    def discard(self, tool: cfg.ToolSpec) -> None:
        label = tool_label(tool)
        for _, names in self.groups():
            names[:] = [name for name in names if name != label and not name.startswith(label + " ::")]
        self.apply_keys.discard(label)
        self.group_keys.pop(label, None)
        self.kinds.pop(label, None)
        self.group_members.pop(label, None)
        self.overrides.pop(label, None)
        self.patch_sources[:] = [entry for entry in self.patch_sources if tool_label(entry[0]) != label]

    def rows(
        self, names: list[str], grouped: bool = True, blocked: frozenset[str] = frozenset()
    ) -> list[tuple[str, list[str], str]]:
        """Collapse per-package and per-part entries onto their component's row: (label, details, first member)."""
        details: dict[str, list[str]] = {}
        members: dict[str, str] = {}
        for entry in names:
            label, _, detail = entry.partition(" :: ")
            key = self.group_keys.get(label, label)
            if not grouped or key in blocked:
                key = label
            bucket = details.setdefault(key, [])
            members.setdefault(key, label)
            if detail and detail not in bucket:
                bucket.append(detail)
        return [(key, items, members[key]) for key, items in details.items()]

    def failed_groups(self) -> frozenset[str]:
        """Groups with at least one failure stay expanded so the broken entry is visible."""
        keys = set()
        for entry in self.failures:
            label = entry.partition(" :: ")[0]
            keys.add(self.group_keys.get(label, label))
        return frozenset(keys)

    def _in_category(self, entry: str, category: str) -> bool:
        label = entry.partition(" :: ")[0]
        override = self.overrides.get(label)
        if override is not None:
            return override == category
        return category in self.group_members.get(label, ())

    def kinds_present(self, category: str) -> list[str]:
        seen = {
            self.kinds.get(entry.partition(" :: ")[0], cfg.UNCLASSIFIED_KIND)
            for _, names in self.groups()
            for entry in names
            if self._in_category(entry, category)
        }
        return [kind for kind in (*cfg.UPDATE_KINDS, cfg.UNCLASSIFIED_KIND) if kind in seen]

    def status_sections(self, category: str, kind: str) -> list[tuple[str, list[str]]]:
        return [
            (
                title,
                [
                    entry
                    for entry in names
                    if self._in_category(entry, category)
                    and self.kinds.get(entry.partition(" :: ")[0], cfg.UNCLASSIFIED_KIND) == kind
                ],
            )
            for title, names in self.groups()
        ]

    def split_groups(self, category: str) -> frozenset[str]:
        """A component whose parts update by different rules is expanded, so no line repeats."""
        kinds: dict[str, set[str]] = {}
        for _, names in self.groups():
            for entry in names:
                label = entry.partition(" :: ")[0]
                if self._in_category(label, category):
                    kinds.setdefault(self.group_keys.get(label, label), set()).add(
                        self.kinds.get(label, cfg.UNCLASSIFIED_KIND)
                    )
        return frozenset(key for key, seen in kinds.items() if len(seen) > 1)

    def table_rows(self, category: str) -> list[tuple[str, str, str, str]]:
        """One table's rows for a category: tool, the kind that updates it, its status, and the detail."""
        blocked = self.failed_groups() | self.split_groups(category)
        rows: list[tuple[str, str, str, str]] = []
        for title, names in self.groups():
            unique = list(dict.fromkeys(entry for entry in names if self._in_category(entry, category)))
            for key, details, member in self.rows(unique, grouped=title not in EXPANDED_STATUSES, blocked=blocked):
                kind = self.kinds.get(member, cfg.UNCLASSIFIED_KIND)
                rows.append((key, kind, STATUS_LABELS.get(title, title.lower()), "; ".join(details)))
        return rows

    def _print_table(self, category: str) -> None:
        rows = self.table_rows(category)
        if not rows:
            return
        columns = TABLE_COLUMNS if any(row[3] for row in rows) else TABLE_COLUMNS[:3]
        print(render_table(rows, columns))
        counts: dict[str, int] = {}
        for row in rows:
            label = "up to date" if row[2] == "-" else row[2]
            counts[label] = counts.get(label, 0) + 1
        print(f"{len(rows)} tool(s): " + ", ".join(f"{count} {status}" for status, count in counts.items()))

    def print(self) -> None:
        """the detail column exists only when a row has something to say."""
        for _parent, parent_title, leaves in taxonomy.PURPOSE_TREE:
            present = [leaf for leaf in leaves if self.table_rows(leaf)]
            if not present:
                continue
            print(f"\n=== {parent_title.upper()} ===")
            for leaf in present:
                print(f"\n{taxonomy.PURPOSE_TITLES[leaf]}:")
                self._print_table(leaf)
        for category, heading in EXTRA_HEADINGS:
            if self.table_rows(category):
                print(f"\n=== {heading.upper()} ===")
                self._print_table(category)


ManagedHandler = Callable[[cfg.ToolSpec, Path, Path, bool, UpdateSummary | None], None]
ReleaseInstaller = Callable[[Asset, Path, Path, str], None]
MANAGED_HANDLERS: dict[cfg.ReleaseType, ManagedHandler] = {}
RELEASE_INSTALLERS: dict[cfg.ReleaseType, ReleaseInstaller] = {}
INSTALLERS: dict[str, ReleaseInstaller] = {}
POST_INSTALLERS: dict[str, Callable[[cfg.ToolSpec], None]] = {}
POST_INSTALL_PENDING: dict[str, Callable[[cfg.ToolSpec], bool]] = {}


SOURCE_PATCH_WRITER: Callable[..., Path] | None = None
SOURCE_DIRTY_CHECK: Callable[..., bool] | None = None
SOURCE_AHEAD_CHECK: Callable[..., bool] | None = None
SNAPSHOT_MODIFIERS: dict[str, Callable[[Path], list[str]]] = {}
ASSET_FALLBACKS: dict[str, Callable[[Path], str | None]] = {}
RELEASE_NOTES: dict[str, Callable[[Release], None]] = {}
RELEASE_RESOLVERS: dict[str, Callable[[cfg.ToolSpec, UpdateHooks | None], tuple[Release, Asset]]] = {}


def report_rebuild(tool: cfg.ToolSpec, summary: UpdateSummary | None) -> None:
    if summary is None:
        print("[INFO] Status: UPSTREAM CHANGED; MANUAL MERGE/REBUILD REQUIRED")
    else:
        summary.record(tool, "manual_rebuild")


def report_source_build(tool: cfg.ToolSpec, summary: UpdateSummary | None) -> None:
    """A clean checkout the updater may fast-forward, still compiled by hand afterwards."""
    if summary is None:
        print("[INFO] Status: SOURCE UPDATE AVAILABLE; BUILD REQUIRED")
    else:
        summary.record(tool, "source_build", actionable=True)


def report_local_changes(tool: cfg.ToolSpec, summary: UpdateSummary | None) -> None:
    """Local edits would abort the pull. Report them instead of raising."""
    report_rebuild(tool, summary)
    print("[INFO] Status: LOCAL CHANGES NEED MERGING")


def decode_release(raw: object, where: str) -> Release:
    """Decode one GitHub release object, dropping assets that lack their name or URL."""
    if not isinstance(raw, dict):
        raise UpdateError(f"{where}: expected a JSON object")
    raw_assets = raw.get("assets")
    tag, published, prerelease = raw.get("tag_name"), raw.get("published_at"), raw.get("prerelease")
    if not isinstance(raw_assets, list) or not isinstance(tag, str) or not isinstance(published, str):
        raise UpdateError(f"{where}: release fields are malformed")
    if not isinstance(prerelease, bool):
        raise UpdateError(f"{where}: prerelease flag is malformed")
    assets: list[Asset] = []
    for entry in raw_assets:
        if not isinstance(entry, dict):
            continue
        name, url = entry.get("name"), entry.get("browser_download_url")
        if not isinstance(name, str) or not isinstance(url, str):
            continue
        asset: Asset = {"name": name, "browser_download_url": url}
        size = entry.get("size")
        if isinstance(size, int) and not isinstance(size, bool):
            asset["size"] = size
        digest = entry.get("digest")
        if "digest" in entry and (digest is None or isinstance(digest, str)):
            asset["digest"] = digest
        assets.append(asset)
    release: Release = {"assets": assets, "tag_name": tag, "published_at": published, "prerelease": prerelease}
    body = raw.get("body")
    if "body" in raw and (body is None or isinstance(body, str)):
        release["body"] = body
    return release


def _release_candidates(tool: cfg.ToolSpec, raw_releases: object) -> list[Release]:
    """Decode the release response into the candidate list this tool type tracks."""
    if not isinstance(raw_releases, list):
        if tool.release_type == cfg.ReleaseType.PRERELEASE:
            raise UpdateError(f"{tool.name}: release list is malformed")
        return [decode_release(raw_releases, tool.name)]
    decoded = [decode_release(raw, tool.name) for raw in raw_releases if isinstance(raw, dict)]
    if tool.release_type == cfg.ReleaseType.PRERELEASE:
        candidates = [release for release in decoded if release["prerelease"]]
        if not candidates:
            raise UpdateError("No prerelease found")
        return candidates
    candidates = [release for release in decoded if not release["prerelease"]]
    if not candidates:
        raise UpdateError("No release found")
    return candidates


def _matching_asset(tool: cfg.ToolSpec, release: Release) -> Asset | None:
    pattern = tool.asset_pattern or ""
    return next((asset for asset in release["assets"] if re.search(pattern, asset["name"])), None)


def get_release(tool: cfg.ToolSpec, *, hooks: UpdateHooks | None = None) -> tuple[Release, Asset]:
    """Newest matching release outside the cooldown window, falling back to the newest asset match."""
    if tool.repo is None or tool.asset_pattern is None:
        raise UpdateError(f"Tool {tool.name} is missing release configuration")
    releases = _release_candidates(tool, json_fetcher(hooks)(f"{github.API}/repos/{tool.repo}/releases"))
    matches: list[tuple[Release, Asset]] = []
    for release in releases:
        asset = _matching_asset(tool, release)
        if asset:
            matches.append((release, asset))
    if not matches:
        raise UpdateError(f"Asset not found. Pattern: {tool.asset_pattern}")
    selected = next(
        ((release, asset) for release, asset in matches if not _within_cooldown(tool, release["published_at"])),
        matches[0],
    )
    release, asset = selected
    if release is not releases[0]:
        print(f"[INFO] Status: {releases[0]['tag_name']} is not eligible; using {release['tag_name']}")
    return release, asset


def _version_cache(hooks: UpdateHooks | None = None) -> dict[str, dict[str, object]]:
    path = VERSION_CACHE if hooks is None or hooks.version_cache is None else hooks.version_cache
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {key: value for key, value in payload.items() if isinstance(value, dict)}


def _save_version_cache(cache: dict[str, dict[str, object]], hooks: UpdateHooks | None = None) -> None:
    """a cache that cannot be written only costs the next check's startup time."""
    path = VERSION_CACHE if hooks is None or hooks.version_cache is None else hooks.version_cache
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def get_local_version(tool: cfg.ToolSpec, exe: Path, *, hooks: UpdateHooks | None = None) -> str | None:
    if not exe.exists():
        print("[INFO] Local: NOT FOUND")
        return None

    try:
        stat = exe.stat()
    except OSError:
        stat = None
    key = str(exe.resolve()) if stat is not None else None
    if stat is not None and key is not None:
        cached = _version_cache(hooks).get(key)
        if (
            cached
            and cached.get("mtime_ns") == stat.st_mtime_ns
            and cached.get("size") == stat.st_size
            and cached.get("regex") == tool.version_regex
            and cached.get("prefix") == tool.version_prefix
        ):
            version = cached.get("version")
            return str(version) if version else None

    env = os.environ.copy()
    env["TEMP"] = env["TMP"] = str(project_cfg.component("shared").cache_dir / "framework_updates")
    result = command_runner(hooks)(
        [str(exe), "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=30
    )
    text = result.stdout + result.stderr

    print(text.strip())
    if tool.version_regex:
        m = re.search(tool.version_regex, text)
        if m:
            version = f"{tool.version_prefix}{m.group(1)}"
            if stat is not None and key is not None:
                cache = _version_cache(hooks)
                cache[key] = {
                    "mtime_ns": stat.st_mtime_ns,
                    "size": stat.st_size,
                    "regex": tool.version_regex,
                    "prefix": tool.version_prefix,
                    "version": version,
                }
                _save_version_cache(cache, hooks)
            return version
    return None


def download_asset(asset: Asset, tmp_dir: Path, *, hooks: UpdateHooks | None = None) -> Path:
    dest_file = tmp_dir / asset["name"]
    tmp_dir.mkdir(parents=True, exist_ok=True)
    get = requests.get if hooks is None or hooks.http_get is None else hooks.http_get
    resp = get(asset["browser_download_url"], stream=True, timeout=60)
    resp.raise_for_status()
    with open(dest_file, "wb") as f:
        for chunk in resp.iter_content(chunk_size=1 << 20):
            f.write(chunk)
    digest = asset.get("digest")
    if digest and digest.startswith("sha256:"):
        with dest_file.open("rb") as downloaded:
            actual_digest = hashlib.file_digest(downloaded, "sha256").hexdigest()
        if actual_digest != digest.removeprefix("sha256:"):
            raise UpdateError(f"Downloaded asset checksum mismatch: {asset['name']}")
    return dest_file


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
    dest_file = download_asset(asset, tmp_dir, hooks=hooks)
    staged = staging_directory(tmp_dir, prefix=dest_dir.name + "-")
    if any(dest_file.name.endswith(suffix) for suffix in (".zip", ".tar.gz", ".tar.bz2", ".tar.xz", ".tar")):
        shutil.unpack_archive(str(dest_file), str(staged))
    else:
        shutil.copy(dest_file, staged / exe_name)
    if not (staged / exe_name).is_file():
        matches = list(staged.rglob(exe_name))
        if len(matches) == 1:
            staged = matches[0]
            for _ in Path(exe_name).parts:
                staged = staged.parent
    if not (staged / exe_name).is_file():
        raise UpdateError(f"Downloaded release is missing {exe_name}")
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
    check_output = _check_output(hooks)
    return check_output(["git", "-C", str(dest_dir), "rev-parse", "HEAD"], text=True).strip()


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


def _age_days(stamp_text: str) -> float | None:
    """Age in days of an ISO stamp, or None when it does not parse."""
    try:
        stamp = datetime.fromisoformat(stamp_text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (datetime.now(stamp.tzinfo or UTC) - stamp).total_seconds() / 86400


def _within_cooldown(tool: cfg.ToolSpec, published_at: str) -> bool:
    """Whether a release stamp is inside the tool's cooldown window."""
    if tool.cooldown_days <= 0:
        return False
    age_days = _age_days(published_at)
    return age_days is not None and age_days < tool.cooldown_days


def release_too_young(tool: cfg.ToolSpec, published_at: str) -> bool:
    """True inside the tool's cooldown window. An unparsable stamp never defers an update."""
    if not _within_cooldown(tool, published_at):
        return False
    age_days = _age_days(published_at)
    print(f"[INFO] {tool.name}: release is {age_days:.1f}d old, cooldown {tool.cooldown_days}d; deferred")
    return True


def _commit_stamp(entry: dict[str, Any]) -> str:
    """The committer date of one API commit entry, author date as fallback."""
    commit = entry.get("commit") or {}
    for role in ("committer", "author"):
        stamp = (commit.get(role) or {}).get("date")
        if stamp:
            return str(stamp)
    return ""


def aged_commit(tool: cfg.ToolSpec, entries: list[dict[str, Any]]) -> str | None:
    """Newest listed commit at least cooldown_days old, so a moving branch still updates, at a lag.

    An entry with no parseable stamp counts as aged: no evidence of youth, no deferral. None when every listed commit
    is inside the window.
    """
    for entry in entries:
        age = _age_days(_commit_stamp(entry))
        if age is None or age >= tool.cooldown_days:
            return str(entry["sha"])
    return None


def _commit_entries(payload: object, tool_name: str, repo: str | None) -> list[dict[str, Any]]:
    """The commits-list payload as entries. a single-commit object wraps as one entry for test doubles."""
    entries = payload if isinstance(payload, list) else [payload] if isinstance(payload, dict) else []
    if not entries or not all(isinstance(entry, dict) and "sha" in entry for entry in entries):
        raise UpdateError(f"{tool_name}: commit response for {repo} carries no commits")
    return entries


def branch_commits(tool: cfg.ToolSpec, *, hooks: UpdateHooks | None = None) -> list[dict[str, Any]]:
    """Newest-first commits on the tool's branch, one API page."""
    payload = json_fetcher(hooks)(f"{github.API}/repos/{tool.repo}/commits?sha={tool.branch}&per_page=100")
    return _commit_entries(payload, tool.name, tool.repo)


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
        return needed and not release_too_young(tool, remote_stamp)
    local_version = get_local_version(tool, exe)
    latest_version = release["tag_name"]
    print(render_fields((("Local version", local_version or "not installed"), ("Latest version", latest_version))))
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


def selected_for_apply(tools: list[cfg.ToolSpec], summary: UpdateSummary) -> list[cfg.ToolSpec]:
    """Tools with a found update, plus post-install steps that still have work to do."""
    return [
        tool
        for tool in tools
        if tool_label(tool) in summary.apply_keys
        or (tool.name in POST_INSTALLERS and POST_INSTALL_PENDING.get(tool.name, lambda _tool: False)(tool))
    ]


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
        print(f"\n[INFO] Build: {project_cfg.BAT_DIR / 'build_frameworks.bat'} --build")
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
