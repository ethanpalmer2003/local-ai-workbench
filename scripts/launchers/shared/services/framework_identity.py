"""Build and version identity for measured VRAM framework rows."""

import re
from functools import cache
from pathlib import Path

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg


@cache
def framework_build(framework: str) -> str:
    """The installed build type a framework name runs on this host."""
    if framework == "sdcpp":
        return base_cfg.SDCPP_SERVICE.build
    if framework == "comfyui":
        return "rocm"
    if framework == "audiocpp":
        return "vulkan"
    if framework == "llamacpp":
        return base_cfg.llamacpp_build("coding")
    return "unknown"


def _release_asset(directory: Path | None) -> str | None:
    if directory is None:
        return None
    marker = directory / ".release_asset"
    if not marker.is_file():
        return None
    try:
        return marker.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _git_commit(directory: Path) -> str | None:
    git_dir = directory / ".git"
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref = head.removeprefix("ref: ").strip()
            ref_file = git_dir / ref
            if ref_file.is_file():
                commit = ref_file.read_text(encoding="utf-8").strip()
            else:
                packed = (git_dir / "packed-refs").read_text(encoding="utf-8")
                commit = next((line.split(" ", 1)[0] for line in packed.splitlines() if line.endswith(f" {ref}")), "")
        else:
            commit = head
    except OSError:
        return None
    return commit[:8] or None


def _comfyui_version() -> str | None:
    version_file = project_cfg.COMFYUI_ROCM_DIR / "comfyui_version.py"
    try:
        match = re.search(r'__version__\s*=\s*"([^"]+)"', version_file.read_text(encoding="utf-8"))
    except OSError:
        return None
    version = match.group(1) if match else None
    commit = _git_commit(project_cfg.COMFYUI_ROCM_DIR)
    if version and commit:
        return f"{version}+{commit}"
    return version or commit


@cache
def framework_version(framework: str, build: str | None = None) -> str | None:
    """The installed release or commit version for one framework and build, without starting a process."""
    selected = framework_build(framework) if build is None else build
    if framework == "sdcpp":
        return _release_asset(base_cfg.SDCPP_BUILDS.get(selected))
    if framework == "audiocpp":
        directory = (
            project_cfg.AUDIOCPP_ROCM_DIR if selected in ("rocm", "rocm-release") else project_cfg.AUDIOCPP_VULKAN_DIR
        )
        return _release_asset(directory)
    if framework == "comfyui":
        return _comfyui_version()
    if framework == "llamacpp":
        build_info = base_cfg.LLAMACPP_BUILDS.get(selected)
        directory = build_info.bin_dir if build_info else None
        return _release_asset(directory)
    return None
