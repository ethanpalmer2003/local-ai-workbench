"""The OS-neutral facade over the Windows and Linux platform packages."""

from pathlib import Path

from scripts.shared.platform.selection import (
    IS_WINDOWS,
    SUPPORTED_TARGETS,
    TARGET,
    UnsupportedPlatformError,
    current_target,
    python_platform,
)

if IS_WINDOWS:
    from scripts.shared.platform.windows import desktop as _desktop
    from scripts.shared.platform.windows import execution as _execution
    from scripts.shared.platform.windows import paths as _paths
else:
    from scripts.shared.platform.linux import desktop as _desktop
    from scripts.shared.platform.linux import execution as _execution
    from scripts.shared.platform.linux import paths as _paths

EXE_SUFFIX = _paths.EXE_SUFFIX
VENV_BIN_NAME = _paths.VENV_BIN_NAME
HSA_RUNTIME_NAME = _paths.HSA_RUNTIME_NAME


def rocm_dist_dir(windows_data_dir: Path) -> Path:
    """The AMD ROCm root this target uses for runtime builds."""
    return _paths.rocm_root(windows_data_dir)


def rocm_program_root() -> Path:
    """The system AMD ROCm program root this target uses."""
    return _paths.rocm_program_root()


def vulkan_sdk_dir(windows_data_dir: Path) -> Path:
    """The Vulkan SDK root this target uses for source builds."""
    return _paths.vulkan_sdk_dir(windows_data_dir)


def open_url(url: str) -> bool:
    """Open a URL through this target's desktop handoff."""
    return _desktop.open_url(url)


def execution_token() -> dict[str, bool] | None:
    """Read this target's process-token facts, or None when the target carries none."""
    return _execution.execution_token()


__all__ = [
    "EXE_SUFFIX",
    "HSA_RUNTIME_NAME",
    "IS_WINDOWS",
    "SUPPORTED_TARGETS",
    "TARGET",
    "UnsupportedPlatformError",
    "VENV_BIN_NAME",
    "current_target",
    "execution_token",
    "open_url",
    "python_platform",
    "rocm_dist_dir",
    "rocm_program_root",
    "vulkan_sdk_dir",
]
