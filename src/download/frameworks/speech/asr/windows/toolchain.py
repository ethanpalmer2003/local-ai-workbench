"""Windows Visual Studio and Vulkan toolchain resolution for the Whisper build."""

import os
from pathlib import Path

from src.config import project_config as project_cfg
from src.download.frameworks import update_shared as shared
from src.download.frameworks.windows import native_build
from src.shared.platform.executables import which_executable

__all__ = ["toolchain"]


def toolchain() -> tuple[dict[str, str], str, str, Path]:
    """Resolve the Visual Studio environment, Vulkan SDK, CMake and Ninja."""
    env = native_build.visual_studio_environment("speech/asr/whispercpp")
    path = str(project_cfg.TOOL_BIN_DIR) + os.pathsep + env.get("PATH", "")
    env["PATH"] = path
    sdk = Path(env.get("VULKAN_SDK", ""))
    if not (sdk / "Bin/glslc.exe").is_file():
        sdk = project_cfg.VULKAN_SDK_DIR
    if not (sdk / "Bin/glslc.exe").is_file() or not (sdk / "Lib/vulkan-1.lib").is_file():
        raise shared.UpdateError("Set VULKAN_SDK to an installed Windows Vulkan SDK")
    cmake = which_executable("cmake", path=path)
    ninja = which_executable("ninja", path=path)
    if not cmake or not ninja:
        raise shared.UpdateError("CMake and Ninja are required in the Visual Studio build environment")
    return env, cmake, ninja, sdk
