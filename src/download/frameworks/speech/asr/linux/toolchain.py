"""Linux environment Vulkan SDK and CMake/Ninja resolution for the Whisper build."""

import os
from pathlib import Path

from src.config import project_config as project_cfg
from src.download.frameworks import update_shared as shared
from src.shared.platform.executables import which_executable

__all__ = ["toolchain"]


def toolchain() -> tuple[dict[str, str], str, str, Path]:
    """Resolve the Vulkan SDK, CMake and Ninja from the environment and PATH."""
    env = dict(os.environ)
    sdk = Path(env.get("VULKAN_SDK") or "/usr")
    if not (sdk / "bin" / project_cfg.exe_name("glslc")).is_file() or not (sdk / "lib" / "libvulkan.so").is_file():
        raise shared.UpdateError("Set VULKAN_SDK to an installed Vulkan SDK with bin/glslc and lib/libvulkan.so")
    cmake = which_executable("cmake", path=env.get("PATH"))
    ninja = which_executable("ninja", path=env.get("PATH"))
    if not cmake or not ninja:
        raise shared.UpdateError("CMake and Ninja are required on PATH")
    return env, cmake, ninja, sdk
