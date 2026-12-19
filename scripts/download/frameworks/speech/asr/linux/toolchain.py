"""Linux environment Vulkan SDK and CMake/Ninja resolution for the Whisper build."""

import os
import shutil
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import update_shared as shared

__all__ = ["toolchain"]


def toolchain() -> tuple[dict[str, str], str, str, Path]:
    """Resolve the Vulkan SDK, CMake and Ninja from the environment and PATH."""
    env = dict(os.environ)
    sdk = Path(env.get("VULKAN_SDK") or "/usr")
    if not (sdk / "bin" / project_cfg.exe_name("glslc")).is_file() or not (sdk / "lib" / "libvulkan.so").is_file():
        raise shared.UpdateError("Set VULKAN_SDK to an installed Vulkan SDK with bin/glslc and lib/libvulkan.so")
    cmake = shutil.which("cmake", path=env.get("PATH"))
    ninja = shutil.which("ninja", path=env.get("PATH"))
    if not cmake or not ninja:
        raise shared.UpdateError("CMake and Ninja are required on PATH")
    return env, cmake, ninja, sdk
