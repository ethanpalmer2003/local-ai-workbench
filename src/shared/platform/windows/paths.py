"""Windows 11 path, executable and host-tool bindings.

These constants are the fallback versions this checkout expects when no installed SDK folder is present.
The prerequisites updater installs and updates those folders, and native builds resolve them here.
"""

import os
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from src.shared.platform.executables import configured_or_path
from src.shared.platform.versioned_paths import newest_versioned

__all__ = [
    "EXE_SUFFIX",
    "HSA_RUNTIME_NAME",
    "MSVC_VERSION",
    "ROCM_DIST_NAME",
    "ROCM_PROGRAM_ROOT",
    "VENV_BIN_NAME",
    "VULKAN_SDK_VERSION",
    "VSWHERE_PATH",
    "VS_BUILDTOOLS_PATH",
    "WINDOWS_KITS_PATH",
    "WINDOWS_SDK_VERSION",
    "WindowsToolPaths",
    "codex_cli",
    "ensure_directory_link",
    "hrx_runtime_environment",
    "rocm_program_root",
    "rocm_root",
    "tool_paths",
    "ubuntu_release_version",
    "vulkan_sdk_dir",
]

EXE_SUFFIX = ".exe"
VENV_BIN_NAME = "Scripts"
HSA_RUNTIME_NAME = "hsa-runtime64.dll"
ROCM_DIST_NAME = "therock-dist-windows-gfx110X-all-10.2.0a20260927"
VULKAN_SDK_VERSION = "1.4.357.0"
ROCM_PROGRAM_ROOT = "C:/Program Files/AMD/ROCm"
VSWHERE_PATH = "C:/Program Files (x86)/Microsoft Visual Studio/Installer/vswhere.exe"
WINDOWS_KITS_PATH = "C:/Program Files (x86)/Windows Kits/10"
WINDOWS_SDK_VERSION = "10.0.26100.0"
VS_BUILDTOOLS_PATH = "C:/Program Files (x86)/Microsoft Visual Studio/2022/BuildTools"
MSVC_VERSION = "14.44.35207"


@dataclass(frozen=True)
class WindowsToolPaths:
    """Windows SDK and Visual Studio paths used by native builds."""

    vswhere_exe: Path
    windows_kits_root: Path
    windows_sdk_version: str
    vs_buildtools_root: Path
    msvc_version: str
    msvc_root: Path
    rc_exe: Path


def _bundled_root(platform_dir: Path, env: Mapping[str, str] | None, *parts: str) -> Path:
    del env
    return platform_dir.joinpath(*parts)


def rocm_root(platform_dir: Path, env: Mapping[str, str] | None = None) -> Path:
    """The Windows TheRock ROCm runtime root under the platform data directory."""
    del env
    installed = newest_versioned(platform_dir / "ROCm", "therock-dist-windows-gfx110X-all-")
    if installed is not None:
        return installed
    return _bundled_root(platform_dir, None, "ROCm", ROCM_DIST_NAME)


def rocm_program_root(env: Mapping[str, str] | None = None) -> Path:
    """The installed system AMD ROCm root, or the environment's configured override."""
    values = os.environ if env is None else env
    return Path(values.get("AMD_ROCM_ROOT") or ROCM_PROGRAM_ROOT)


def vulkan_sdk_dir(platform_dir: Path, env: Mapping[str, str] | None = None) -> Path:
    """The Windows Vulkan SDK root under the platform data directory."""
    values = os.environ if env is None else env
    override = values.get("VULKAN_SDK")
    if override:
        return Path(override)
    installed = newest_versioned(platform_dir / "VulkanSDK")
    if installed is not None:
        return installed
    return _bundled_root(platform_dir, None, "VulkanSDK", VULKAN_SDK_VERSION)


def ubuntu_release_version() -> str | None:
    """Windows follows no Ubuntu release."""
    return None


def hrx_runtime_environment(runtime_dir: Path, existing: Mapping[str, str | None] | None = None) -> dict[str, str]:
    """The Windows HRX runtime needs no extra library-search variable."""
    del runtime_dir, existing
    return {}


def ensure_directory_link(alias: Path, target: Path) -> None:
    """Create a Windows directory junction at alias pointing at target."""
    subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(target)], check=True, capture_output=True, text=True
    )


def codex_cli(env: Mapping[str, str] | None = None) -> Path | None:
    """The Codex CLI executable from an explicit override, PATH, or the app install."""
    direct = configured_or_path(env, "CODEX_CLI", "codex")
    if direct:
        return direct
    values = os.environ if env is None else env
    local = Path(values.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    candidates = sorted(
        (local / "OpenAI" / "Codex" / "bin").glob("*/codex.exe"), key=lambda path: path.stat().st_mtime, reverse=True
    )
    return candidates[0] if candidates else None


def tool_paths(env: Mapping[str, str] | None = None) -> WindowsToolPaths:
    """Resolve the Windows SDK and Visual Studio paths once."""
    values = os.environ if env is None else env
    kits = Path(values.get("WINDOWS_KITS_ROOT") or WINDOWS_KITS_PATH)
    buildtools = Path(values.get("VS_BUILDTOOLS_ROOT") or VS_BUILDTOOLS_PATH)
    sdk_version = values.get("WINDOWS_SDK_VERSION") or WINDOWS_SDK_VERSION
    msvc_version = values.get("MSVC_VERSION") or MSVC_VERSION
    msvc = Path(values.get("MSVC_ROOT") or buildtools / "VC" / "Tools" / "MSVC" / msvc_version)
    rc = Path(values.get("RC_PATH") or kits / "bin" / sdk_version / "x64" / "rc.exe")
    return WindowsToolPaths(
        vswhere_exe=Path(values.get("VSWHERE_PATH") or VSWHERE_PATH),
        windows_kits_root=kits,
        windows_sdk_version=sdk_version,
        vs_buildtools_root=buildtools,
        msvc_version=msvc_version,
        msvc_root=msvc,
        rc_exe=rc,
    )
