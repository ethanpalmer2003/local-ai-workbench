"""The rdna-boosts patch set, taken from a release tarball at a pinned tag instead of a branch.

The repo publishes the patch tree as `patches.tar.gz` beside `release.json` and a combined patch, and tags
every drop (`v17-4f9dfa0e3-r321`), so a build records the patch set it used. `release.json`'s `release` field
is the tag and its `base` is the llama.cpp commit to check out. It is a separate asset, because the tarball
holds only `patches/`.
the combined patch beside the tarball is one squashed file, which would lose the per-patch skip report
"""

import json
import re
import shutil
from pathlib import Path

from scripts.download.frameworks import update_shared as shared
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec

__all__ = ["asset_named", "ensure", "install", "local_release", "process_tool"]

REPO = "stew675/llama-cpp-rdna-boosts"
PATCH_ASSET = r"^patches\.tar\.gz$"
RELEASE_ASSET = r"^release\.json$"
RELEASE_JSON = "release.json"
TOOL = ToolSpec(
    "llamacpp/additions/llama-cpp-rdna-boosts", "", ReleaseType.PATCHES, repo=REPO, asset_pattern=PATCH_ASSET
)


def local_release(destination: Path) -> str | None:
    """The tag the installed patch set records, or None when nothing is installed."""
    marker = destination / RELEASE_JSON
    if not marker.is_file():
        return None
    payload = json.loads(marker.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return None
    release = payload.get("release")
    return str(release) if release else None


def asset_named(release: shared.Release, pattern: str) -> shared.Asset:
    """The one asset of a release whose name matches, named by the pattern that selected it."""
    asset = next((item for item in release["assets"] if re.search(pattern, item["name"])), None)
    if asset is None:
        raise shared.UpdateError(f"{release['tag_name']} has no asset matching {pattern}")
    return asset


def install(
    release: shared.Release, destination: Path, temporary: Path, *, hooks: shared.UpdateHooks | None = None
) -> None:
    """Unpack `patches/` and place the `release.json` that names it, in one staged tree.

    the tarball holds `patches/` at its root with no wrapper
    folder, so it is installed as shipped
    """
    archive = shared.download_asset(asset_named(release, PATCH_ASSET), temporary, hooks=hooks)
    metadata = shared.download_asset(asset_named(release, RELEASE_ASSET), temporary, hooks=hooks)
    staged = shared.staging_directory(temporary, prefix="rdna-patches-")
    shutil.unpack_archive(str(archive), str(staged))
    if not (staged / "patches").is_dir():
        raise shared.UpdateError("rdna-boosts patch tarball has no patches/ folder")
    shutil.copy2(metadata, staged / RELEASE_JSON)
    if hooks is not None and hooks.replace is not None:
        hooks.replace(staged, destination)
    else:
        shared.replace_installation(staged, destination)


def _release(tool: ToolSpec, hooks: shared.UpdateHooks | None) -> tuple[shared.Release, shared.Asset]:
    if hooks is not None and hooks.get_release is not None:
        return hooks.get_release(tool)
    return shared.get_release(tool, hooks=hooks)


def process_tool(
    tool: ToolSpec,
    dest_dir: Path,
    tmp_dir: Path,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    hooks: shared.UpdateHooks | None = None,
    allow_fresh: bool = False,
) -> None:
    """Compare the installed patch set with the newest release, then install it unless this is a check."""
    release, _asset = _release(tool, hooks)
    local = local_release(dest_dir)
    print(f"[INFO] Local release : {local or 'NOT INSTALLED'}")
    print(f"[INFO] Latest release: {release['tag_name']}")
    if local == release["tag_name"]:
        print("[INFO] Status: UP TO DATE")
        if summary is not None:
            summary.record(tool, "current")
        return
    if not allow_fresh and shared.release_too_young(tool, release["published_at"]):
        if summary is not None:
            summary.record(tool, "current")
        return
    print("[INFO] Status: UPDATE AVAILABLE")
    if summary is not None:
        summary.record(tool, "available")
    if check_only:
        return
    install(release, dest_dir, tmp_dir, hooks=hooks)
    print("[INFO] Status: UPDATED")


def ensure(
    destination: Path, temporary: Path, *, allow_fresh: bool = False, hooks: shared.UpdateHooks | None = None
) -> None:
    """Install the newest aged patch set where a build needs one, ahead of whatever the catalog reports.

    With nothing installed and the newest release inside the window, deferring leaves the build no patch set at all.
    That case fails loud instead: rerun with the latest flag to take the fresh release.
    """
    process_tool(TOOL, destination, temporary, False, None, hooks=hooks, allow_fresh=allow_fresh)
    if local_release(destination) is None:
        raise shared.UpdateError(
            "no aged rdna-boosts patch set is installed; rerun the build with --latest to take the newest release"
        )
