"""llama.cpp release, source and support-tool catalog."""

import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.config import project_config as project_cfg
from src.download.frameworks import update_shared as shared
from src.download.frameworks.llamacpp import rdna_release
from src.download.frameworks.llamacpp.hrx import fixes as hrx_fixes
from src.download.frameworks.llamacpp.hrx.tools import hrx_tools
from src.download.frameworks.update_types import ReleaseType, ToolSpec
from src.shared.platform import api as platform_api

_SPEC = platform_api.target_module("src.download.frameworks", "download_specs").LLAMACPP


def _revert_registry_fixes(
    tool: ToolSpec, directory: Path, command: list[str], check_only: bool, hooks: shared.UpdateHooks | None
) -> str | None:
    """Revert applied registry patches, or report whether a check-only update can revert them."""
    repository = hrx_fixes.repository_for(directory)
    if repository is None:
        return None
    if check_only:
        if not hrx_fixes.reverse_ready(repository):
            return None
        print(f"[INFO] {tool.name}: registry fixes revert before source update")
        return ""
    if hrx_fixes.revert(repository) != 0:
        return None
    run = shared.command_runner(hooks)
    dirty = run([*command, "status", "--porcelain"], capture_output=True, text=True, check=True)
    return str(dirty.stdout)


def source_dirty(
    tool: ToolSpec,
    directory: Path,
    local: str,
    latest: str,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    hooks: shared.UpdateHooks | None = None,
) -> bool | None:
    """HRX checkouts may carry registry patches. revert them so source updates stay current."""
    if not tool.name.startswith("hrx/"):
        return None
    command = ["git", "-c", f"safe.directory={directory.as_posix()}", "-C", str(directory)]
    dirty = shared.command_runner(hooks)(
        [*command, "status", "--porcelain"], capture_output=True, text=True, check=True
    )
    dirty_text = str(dirty.stdout)
    if not dirty_text.strip():
        return False
    reverted = _revert_registry_fixes(tool, directory, command, check_only, hooks)
    if reverted is not None:
        dirty_text = reverted
        if not dirty_text.strip():
            return False
    if local == latest:
        if summary is not None:
            summary.record(tool, "current", "local patches retained")
        print("[INFO] Status: SOURCE UP TO DATE (local patches retained)")
    else:
        shared.report_rebuild(tool, summary)
        if summary is not None:
            summary.patch_sources.append((tool, directory, latest))
        if not check_only:
            folder = shared.snapshot_source_patches(tool, directory, local, latest, dirty_text, hooks=hooks)
            print(f"[INFO] Patch snapshot: {folder}")
    return True


def source_ahead(tool: ToolSpec, directory: Path, *, hooks: shared.UpdateHooks | None = None) -> bool:
    if not tool.name.startswith("hrx/"):
        return False
    command = ["git", "-c", f"safe.directory={directory.as_posix()}", "-C", str(directory)]
    result = shared.command_runner(hooks)(
        [*command, "rev-list", "--count", f"origin/{tool.branch}..HEAD"], capture_output=True, text=True, check=True
    )
    return int(result.stdout.strip()) > 0


def release_notes(release: shared.Release) -> None:
    rocm = re.search(r"\*\*ROCm Version\*\*:\s*([^\r\n]+)", release.get("body") or "")
    print(f"[INFO] Latest ROCm: {rocm.group(1).strip() if rocm else 'UNKNOWN (release notes omit version)'}")


def _linked_stable(
    tool: ToolSpec, stable: shared.Release, nightly_tag: str, fetch_json: Callable[..., Any]
) -> tuple[shared.Release, shared.Asset]:
    if tool.asset_pattern is None:
        raise shared.UpdateError(f"Tool {tool.name} is missing release configuration")
    nightly = shared.decode_release(
        fetch_json(f"{shared.github.API}/repos/{tool.repo}/releases/tags/{nightly_tag}"), tool.name
    )
    asset = shared.release_asset(nightly, tool.asset_pattern, label=f"{tool.name}: {nightly['tag_name']}")
    print(f"[INFO] Stable build: {stable['tag_name']} -> {nightly['tag_name']}")
    release: shared.Release = {
        "assets": [asset],
        "tag_name": stable["tag_name"],
        "published_at": stable["published_at"],
        "prerelease": stable["prerelease"],
    }
    return release, asset


def stable_release(tool: ToolSpec, hooks: shared.UpdateHooks | None = None) -> tuple[shared.Release, shared.Asset]:
    """Resolve the newest aged stable llama.cpp tag to the official nightly build it names."""
    fetch_json = shared.json_fetcher(hooks)
    first: tuple[shared.Release, str] | None = None
    for page in shared.release_pages(tool, hooks=hooks):
        for stable in page:
            linked = re.search(r"\*\*Nightly build:\*\*[^\n]*\[(b\d+)\]", stable.get("body") or "")
            if linked is None:
                continue
            if first is None:
                first = (stable, linked.group(1))
            if shared.within_cooldown(tool, stable["published_at"]):
                continue
            return _linked_stable(tool, stable, linked.group(1), fetch_json)
    if first is None:
        raise shared.UpdateError(f"{tool.name}: stable release names no nightly build")
    stable, nightly_tag = first
    return _linked_stable(tool, stable, nightly_tag, fetch_json)


def rdna_tools() -> tuple[ToolSpec, ...]:
    """the patch set tracks its own releases. The RDNA build that consumes it is hand-run and parked."""
    return (
        ToolSpec(
            "llamacpp/source",
            "",
            ReleaseType.SOURCE,
            repo="ggml-org/llama.cpp",
            branch="master",
            manual_merge=True,
            rebuild_required=True,
            in_use=False,
            deferred_reason=(
                "patched RDNA workspace: the rdna-boosts entry owns the supported baseline, "
                "and the RDNA build resets to it and reapplies patches"
            ),
        ),
        rdna_release.TOOL,
    )


TOOLS = [
    *hrx_tools(),
    ToolSpec(
        "llamacpp/vulkan",
        project_cfg.exe_name("llama-cli"),
        ReleaseType.PRERELEASE,
        repo="ggml-org/llama.cpp",
        asset_pattern=_SPEC["vulkan"],
        version_regex=r"build (\d+)",
        version_prefix="b",
    ),
    ToolSpec(
        "llamacpp/vulkan-stable",
        project_cfg.exe_name("llama-cli"),
        ReleaseType.RELEASE,
        repo="ggml-org/llama.cpp",
        asset_pattern=_SPEC["vulkan"],
        version_regex=r"version: (\d+\.\d+\.\d+)",
        version_prefix="v",
    ),
    *rdna_tools(),
    ToolSpec(
        "llamacpp/additions/sccache",
        project_cfg.exe_name("sccache"),
        ReleaseType.RELEASE,
        repo="mozilla/sccache",
        asset_pattern=_SPEC["sccache"],
        version_regex=r"sccache (\d+\.\d+\.\d+)",
        version_prefix="v",
        install_subdir="bin",
    ),
    ToolSpec(
        name="llamacpp/rocm-lemonade",
        repo="lemonade-sdk/llamacpp-rocm",
        exe=project_cfg.exe_name("llama-cli"),
        asset_pattern=_SPEC["lemonade"],
        release_type=ReleaseType.DATE,
    ),
]


def snapshot_source_patches(
    tool: ToolSpec, dest_dir: Path, local: str, latest: str, status: str, *, hooks: shared.UpdateHooks | None = None
) -> Path:
    command = ["git", "-c", f"safe.directory={dest_dir.as_posix()}", "-C", str(dest_dir)]
    patch_bytes = shared.command_runner(hooks)(
        [*command, "diff", "--binary", "HEAD"], capture_output=True, check=True
    ).stdout
    state_root = (
        project_cfg.component("llamacpp").state_dir if hooks is None or hooks.state_dir is None else hooks.state_dir
    )
    folder = state_root / "hrx" / "source-patches" / str(time.time_ns()) / dest_dir.name
    folder.mkdir(parents=True)
    (folder / "local.patch").write_bytes(patch_bytes)
    (folder / "local-work-manifest.json").write_text(
        json.dumps(
            {
                "repo": tool.repo,
                "branch": tool.branch,
                "source": str(dest_dir),
                "base": local,
                "upstream": latest,
                "status": status,
                "untracked_files": "remain in the source checkout",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return folder
