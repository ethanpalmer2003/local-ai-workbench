"""Shared types, status tables and registries for framework updates."""

import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from src.config import project_config as project_cfg
from src.config.shared import framework_taxonomy as taxonomy
from src.download.frameworks import github
from src.download.frameworks import update_types as cfg
from src.shared.tables import render_table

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
    companions: NotRequired[list["Asset"]]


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
