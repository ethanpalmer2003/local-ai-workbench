"""Linux Ubuntu/Mint path, executable and ROCm bindings."""

import os
from collections.abc import Mapping
from pathlib import Path

from scripts.shared.platform.executables import configured_or_path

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
    "vulkan_sdk_dir",
]

EXE_SUFFIX = ""
VENV_BIN_NAME = "bin"
HSA_RUNTIME_NAME = "hsa-runtime64.so.1"
ROCM_PROGRAM_ROOT = "/opt/rocm"


def rocm_root(data_dir: Path, env: Mapping[str, str] | None = None) -> Path:
    """The system AMD ROCm root on Linux, or its configured override."""
    del data_dir
    values = os.environ if env is None else env
    return Path(values.get("AMD_ROCM_ROOT") or ROCM_PROGRAM_ROOT)


def rocm_program_root(env: Mapping[str, str] | None = None) -> Path:
    """The system AMD ROCm install root, or its configured override."""
    return rocm_root(Path(), env)


def vulkan_sdk_dir(data_dir: Path, env: Mapping[str, str] | None = None) -> Path:
    """The Linux Vulkan SDK root."""
    del data_dir
    values = os.environ if env is None else env
    return Path(values.get("VULKAN_SDK") or "/usr")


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
