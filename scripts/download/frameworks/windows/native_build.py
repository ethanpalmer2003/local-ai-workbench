"""Shared Windows compiler environment and logged, bounded native build commands."""

import subprocess
from collections.abc import Callable
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import update_shared as updater
from scripts.shared.platform import api as platform_api
from scripts.shared.platform.windows import paths as windows_paths


def visual_studio_environment(
    component_key: str = "shared",
    *,
    target: str | None = None,
    tool_paths: windows_paths.WindowsToolPaths | None = None,
    generated_dir: Path | None = None,
    runner: Callable[..., str] | None = None,
) -> dict[str, str]:
    if (platform_api.TARGET if target is None else target) != "windows":
        raise updater.UpdateError(
            "The Visual Studio build environment is Windows-only. "
            "Linux builds take the compiler and SDK from the environment"
        )
    paths = windows_paths.tool_paths() if tool_paths is None else tool_paths
    check = subprocess.check_output if runner is None else runner
    installation = check(
        [
            str(paths.vswhere_exe),
            "-latest",
            "-products",
            "*",
            "-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property",
            "installationPath",
        ],
        text=True,
        timeout=30,
    ).strip()
    vcvars = Path(installation) / "VC/Auxiliary/Build/vcvarsall.bat"
    if not vcvars.is_file():
        raise updater.UpdateError("Visual Studio C++ Build Tools are required")
    folder = project_cfg.component(component_key).generated_dir if generated_dir is None else generated_dir
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "build-environment.cmd"
    script.write_text(f'@echo off\ncall "{vcvars}" x64 >nul\nif errorlevel 1 exit /b 1\nset\n', encoding="utf-8")
    output = check(["cmd.exe", "/d", "/c", str(script)], text=True, timeout=180)
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line and not line.startswith("="))


def run(command: list[str], log: Path, env: dict[str, str] | None = None, timeout: int = 900) -> None:
    print(subprocess.list2cmdline(command), flush=True)
    with log.open("w", encoding="utf-8") as output:
        subprocess.run(command, env=env, stdout=output, stderr=subprocess.STDOUT, check=True, timeout=timeout)
