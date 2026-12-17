"""llama.cpp release, source and support-tool catalog.

Unsloth's fork is retired: it existed for the root
Inkling layout, which mainline now runs
"""

import json
import re
import time
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import update_shared as shared
from scripts.download.frameworks.llamacpp import rdna_release
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec
from scripts.shared.platform import api as platform_api

_SPEC = platform_api.target_module("scripts.download.frameworks", "download_specs").LLAMACPP


def source_dirty(
    tool: ToolSpec,
    directory: Path,
    local: str,
    latest: str,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    hooks: shared.UpdateHooks | None = None,
) -> bool:
    if not tool.name.startswith("llamacpp/additions/hrx/"):
        return False
    command = ["git", "-c", f"safe.directory={directory.as_posix()}", "-C", str(directory)]
    dirty = shared.command_runner(hooks)(
        [*command, "status", "--porcelain"], capture_output=True, text=True, check=True
    )
    if not dirty.stdout.strip():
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
            folder = shared.snapshot_source_patches(tool, directory, local, latest, dirty.stdout, hooks=hooks)
            print(f"[INFO] Patch snapshot: {folder}")
    return True


def source_ahead(tool: ToolSpec, directory: Path, *, hooks: shared.UpdateHooks | None = None) -> bool:
    if not tool.name.startswith("llamacpp/additions/hrx/"):
        return False
    command = ["git", "-c", f"safe.directory={directory.as_posix()}", "-C", str(directory)]
    result = shared.command_runner(hooks)(
        [*command, "rev-list", "--count", f"origin/{tool.branch}..HEAD"], capture_output=True, text=True, check=True
    )
    return int(result.stdout.strip()) > 0


def release_notes(release: shared.Release) -> None:
    rocm = re.search(r"\*\*ROCm Version\*\*:\s*([^\r\n]+)", release.get("body") or "")
    print(f"[INFO] Latest ROCm: {rocm.group(1).strip() if rocm else 'UNKNOWN (release notes omit version)'}")


def stable_release(tool: ToolSpec, hooks: shared.UpdateHooks | None = None) -> tuple[shared.Release, shared.Asset]:
    """Resolve the latest stable llama.cpp tag to the official nightly build its release names."""
    fetch_json = shared.json_fetcher(hooks)
    stable = shared.decode_release(fetch_json(f"{shared.github.API}/repos/{tool.repo}/releases/latest"), tool.name)
    linked = re.search(r"\*\*Nightly build:\*\*[^\n]*\[(b\d+)\]", stable.get("body") or "")
    if linked is None:
        raise shared.UpdateError(f"{tool.name}: stable release {stable['tag_name']} names no nightly build")
    nightly = shared.decode_release(
        fetch_json(f"{shared.github.API}/repos/{tool.repo}/releases/tags/{linked.group(1)}"), tool.name
    )
    asset = next((item for item in nightly["assets"] if re.search(tool.asset_pattern or "", item["name"])), None)
    if asset is None:
        raise shared.UpdateError(f"{tool.name}: {nightly['tag_name']} has no asset matching {tool.asset_pattern}")
    print(f"[INFO] Stable build: {stable['tag_name']} -> {nightly['tag_name']}")
    release: shared.Release = {
        "assets": [asset],
        "tag_name": stable["tag_name"],
        "published_at": stable["published_at"],
        "prerelease": stable["prerelease"],
    }
    return release, asset


def hrx_tools() -> tuple[ToolSpec, ...]:
    """a source update is incomplete until the tree is compiled, so the kind is the build."""
    return (
        ToolSpec(
            "llamacpp/additions/hrx/llama.cpp",
            "",
            ReleaseType.SOURCE,
            repo="AMD-Ecosystem/llama.cpp",
            branch="hrx-graph-develop-v2",
            rebuild_required=True,
        ),
        ToolSpec(
            "llamacpp/additions/hrx/hrx-system", "", ReleaseType.SOURCE, repo="ROCm/hrx-system", rebuild_required=True
        ),
        ToolSpec(
            "llamacpp/additions/hrx/rocm-systems",
            "",
            ReleaseType.SOURCE,
            repo="ROCm/rocm-systems",
            branch="develop",
            rebuild_required=True,
        ),
    )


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
        name="llamacpp/rocm/lemonade",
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
