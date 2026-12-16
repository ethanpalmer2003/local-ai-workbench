"""Linux Ubuntu/Mint path, executable and ROCm bindings."""

import os
from collections.abc import Mapping
from pathlib import Path

__all__ = [
    "EXE_SUFFIX",
    "HSA_RUNTIME_NAME",
    "ROCM_PROGRAM_ROOT",
    "VENV_BIN_NAME",
    "rocm_program_root",
    "rocm_root",
    "vulkan_sdk_dir",
]

EXE_SUFFIX = ""
VENV_BIN_NAME = "bin"
HSA_RUNTIME_NAME = "hsa-runtime64.so.1"
ROCM_PROGRAM_ROOT = "/opt/rocm"


def rocm_root(windows_data_dir: Path, env: Mapping[str, str] | None = None) -> Path:
    """The system AMD ROCm root on Linux, or its configured override."""
    values = os.environ if env is None else env
    return Path(values.get("AMD_ROCM_ROOT") or ROCM_PROGRAM_ROOT)


def rocm_program_root(env: Mapping[str, str] | None = None) -> Path:
    """The system AMD ROCm install root, or its configured override."""
    return rocm_root(Path(), env)


def vulkan_sdk_dir(windows_data_dir: Path, env: Mapping[str, str] | None = None) -> Path:
    """The Linux Vulkan SDK root."""
    values = os.environ if env is None else env
    return Path(values.get("VULKAN_SDK") or "/usr")
