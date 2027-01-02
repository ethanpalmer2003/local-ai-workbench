"""Linux Ubuntu/Mint path, executable and ROCm bindings."""

import os
from collections.abc import Mapping
from pathlib import Path

from src.shared.platform.executables import configured_or_path
from src.shared.platform.linux.os_release import ubuntu_release_version
from src.shared.platform.versioned_paths import newest_versioned

__all__ = [
    "EXE_SUFFIX",
    "HSA_RUNTIME_NAME",
    "ROCM_PROGRAM_ROOT",
    "VENV_BIN_NAME",
    "codex_cli",
    "ensure_directory_link",
    "hrx_runtime_environment",
    "rocm_program_root",
    "rocm_root",
    "therock_selected",
    "ubuntu_release_version",
    "vulkan_sdk_dir",
]

EXE_SUFFIX = ""
VENV_BIN_NAME = "bin"
HSA_RUNTIME_NAME = "hsa-runtime64.so.1"
ROCM_PROGRAM_ROOT = "/opt/rocm"


def therock_selected(env: Mapping[str, str] | None = None) -> bool:
    """Whether the environment selects the Linux TheRock ROCm channel."""
    values = os.environ if env is None else env
    return values.get("AI_ROCM_SOURCE") == "therock"


def rocm_root(platform_dir: Path, env: Mapping[str, str] | None = None) -> Path:
    """The installed Ubuntu ROCm root, TheRock fallback, system root or configured override."""
    values = os.environ if env is None else env
    override = values.get("AMD_ROCM_ROOT")
    if override:
        return Path(override)
    if therock_selected(values):
        installed = newest_versioned(platform_dir / "ROCm", "therock-dist-linux-gfx110X-all-")
        return installed if installed is not None else platform_dir / "ROCm"
    ubuntu = platform_dir / "ROCm" / "ubuntu" / "prefix" / "usr"
    if (ubuntu / ".info" / "version").is_file() or (ubuntu / "bin" / "hipcc").is_file():
        return ubuntu
    installed = newest_versioned(platform_dir / "ROCm", "therock-dist-linux-gfx110X-all-")
    if installed is not None:
        return installed
    return Path(ROCM_PROGRAM_ROOT)


def rocm_program_root(env: Mapping[str, str] | None = None) -> Path:
    """The system AMD ROCm install root, or its configured override."""
    return rocm_root(Path(), env)


def vulkan_sdk_dir(platform_dir: Path, env: Mapping[str, str] | None = None) -> Path:
    """The installed LunarG Vulkan SDK root, the system root, or the configured override."""
    values = os.environ if env is None else env
    override = values.get("VULKAN_SDK")
    if override:
        return Path(override)
    installed = newest_versioned(platform_dir / "VulkanSDK")
    if installed is not None:
        return installed
    return Path("/usr")


def hrx_runtime_environment(runtime_dir: Path, existing: Mapping[str, str | None] | None = None) -> dict[str, str]:
    """The Linux HRX runtime finds its shared libraries through the library-path variable."""
    prior = "" if existing is None else str(existing.get("LD_LIBRARY_PATH") or "")
    value = str(runtime_dir) + (os.pathsep + prior if prior else "")
    return {"LD_LIBRARY_PATH": value}


def ensure_directory_link(alias: Path, target: Path) -> None:
    """Create a Linux directory symlink at alias pointing at target."""
    alias.symlink_to(target, target_is_directory=True)


def codex_cli(env: Mapping[str, str] | None = None) -> Path | None:
    """The Codex CLI executable from an explicit override or PATH."""
    return configured_or_path(env, "CODEX_CLI", "codex")
