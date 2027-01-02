"""Linux environment Vulkan SDK and CMake/Ninja resolution for the Whisper build."""

import os
from pathlib import Path

from src.config import project_config as project_cfg
from src.download.frameworks import update_shared as shared
from src.shared.platform.executables import which_executable

__all__ = ["toolchain"]


def toolchain(tool_bin_dir: Path | None = None) -> tuple[dict[str, str], str, str, Path]:
    """Resolve the Vulkan SDK, CMake and Ninja from the environment and PATH."""
    env = dict(os.environ)
    workspace_tools = project_cfg.TOOL_BIN_DIR if tool_bin_dir is None else tool_bin_dir
    sdk = Path(env.get("VULKAN_SDK") or str(project_cfg.VULKAN_SDK_DIR))
    env["VULKAN_SDK"] = str(sdk)
    path = str(workspace_tools) + os.pathsep + env.get("PATH", "")
    env["PATH"] = path
    glslc = sdk / "bin" / project_cfg.exe_name("glslc")
    libraries = [sdk / "lib" / "libvulkan.so", *sdk.glob("lib/**/libvulkan.so")]
    if not glslc.is_file() or not any(library.is_file() for library in libraries):
        raise shared.UpdateError("Set VULKAN_SDK to an installed Vulkan SDK with bin/glslc and libvulkan.so")
    cmake = which_executable("cmake", path=path)
    ninja = which_executable("ninja", path=path)
    if not cmake or not ninja:
        raise shared.UpdateError("CMake and Ninja are required on PATH")
    return env, cmake, ninja, sdk
