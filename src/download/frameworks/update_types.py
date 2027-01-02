"""Shared catalog types. No installation side effects.

how an update replaces files on disk. The summary
nests status under these, in this order
"""

from dataclasses import dataclass
from enum import Enum

from src.config.shared.adoption import COOLDOWN_DAYS


class ReleaseType(str, Enum):
    """a PyPI distribution whose wheel carries a native library."""

    PRERELEASE = "prerelease"
    RELEASE = "release"
    DATE = "date"
    BAT = "bat"
    NPM = "npm"
    SOURCE = "source"
    SNAPSHOT = "snapshot"
    BUILD = "build"
    NATIVE_BUILD = "native-build"
    WHEEL = "wheel"
    SDK = "sdk"
    PATCHES = "patches"
    DESKTOP = "desktop"
    PYPI = "pypi"
    UV_TOOL = "uv-tool"


UPDATE_KINDS = (
    "git fast-forward",
    "github release",
    "npm package",
    "uv tool",
    "app installer",
    "vendor script",
    "git snapshot",
    "git fast-forward + build",
    "git snapshot + build",
    "pip wheel",
    "local build",
)
KIND_OF_RELEASE = {
    ReleaseType.SOURCE: "git fast-forward",
    ReleaseType.RELEASE: "github release",
    ReleaseType.PRERELEASE: "github release",
    ReleaseType.DATE: "github release",
    ReleaseType.NPM: "npm package",
    ReleaseType.UV_TOOL: "uv tool",
    ReleaseType.DESKTOP: "app installer",
    ReleaseType.BAT: "vendor script",
    ReleaseType.SNAPSHOT: "git snapshot",
    ReleaseType.WHEEL: "pip wheel",
    ReleaseType.PYPI: "pip wheel",
    ReleaseType.SDK: "pip wheel",
    ReleaseType.PATCHES: "github release",
    ReleaseType.BUILD: "local build",
    ReleaseType.NATIVE_BUILD: "local build",
}
UNCLASSIFIED_KIND = "unclassified"


def update_kind(tool: "ToolSpec") -> str:
    """The kind that updates this entry. A source that also needs a compile says so."""
    if tool.rebuild_required and tool.release_type in (ReleaseType.SOURCE, ReleaseType.SNAPSHOT):
        return "git snapshot + build" if tool.release_type is ReleaseType.SNAPSHOT else "git fast-forward + build"
    return KIND_OF_RELEASE.get(tool.release_type, UNCLASSIFIED_KIND)


@dataclass
class ToolSpec:
    """per-tool local-version regex, applied to the exe's --version output.

    cooldown_days gates release updates by published_at, defaulting to the shared adoption window.
    Branch-tracked source and snapshot tools adopt the newest
    commit at least that old. Batch tools run a patched copy of their vendor script against a local mirror at that
    commit, and update their custom nodes and wheels to aged targets themselves.
    """

    name: str
    exe: str
    release_type: ReleaseType
    repo: str | None = None
    asset_pattern: str | None = None
    asset_pattern_fallbacks: tuple[str, ...] = ()
    version_regex: str | None = None
    version_prefix: str = ""
    in_use: bool = True
    deferred_reason: str | None = None
    marker_version: bool = False
    package: str | None = None
    extras: tuple[str, ...] = ()
    python: str = ""
    branch: str = "main"
    install_subdir: str = ""
    manual_merge: bool = False
    rebuild_required: bool = False
    feed: str = ""
    channel: str = "latest"
    build_command: tuple[str, ...] = ()
    source_path: str = ""
    source_checkout: str = ""
    gpu_targets: str = ""
    group: str = ""
    tracked_checkouts: str = ""
    cooldown_days: int = COOLDOWN_DAYS
    version_file: str = ""
    installer_args: tuple[str, ...] = ()
