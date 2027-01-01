"""Loom SDK, server and device-tool releases from ROCm/hrx-system.

The release ships three things this repo uses: the `hrx-loom` wheel (the `loom` package plus `loom-fetch`,
`loom-serve` and the other console scripts), a self-contained `loom-serve` executable, and `amdf-info` for
device discovery. The instrumented wheels (`+tracy`, `+debug`, `+asan`) are separate assets and are not
selected here.
the release-profile wheel: a `+tag` or `dev0` version would name another build profile
"""

import json
from pathlib import Path

from src.config import project_config as project_cfg
from src.download.frameworks import update_shared as shared
from src.download.frameworks.update_types import ReleaseType, ToolSpec
from src.shared.platform import api as platform_api
from src.shared.platform.executables import which_executable

_SPEC = platform_api.target_module("src.download.frameworks", "download_specs").LOOM

REPO = "ROCm/hrx-system"
SDK_ASSET = _SPEC["sdk"]
SERVE_ASSET = _SPEC["serve"]
INFO_ASSET = _SPEC["info"]

TOOLS = [
    ToolSpec("loom/sdk", "loom/__init__.py", ReleaseType.SDK, repo=REPO, asset_pattern=SDK_ASSET, cooldown_days=14),
    ToolSpec(
        "loom/serve",
        project_cfg.exe_name("loom-serve"),
        ReleaseType.DATE,
        repo=REPO,
        asset_pattern=SERVE_ASSET,
        cooldown_days=14,
    ),
    ToolSpec(
        "loom/tools",
        project_cfg.exe_name("amdf-info"),
        ReleaseType.DATE,
        repo=REPO,
        asset_pattern=INFO_ASSET,
        cooldown_days=14,
    ),
]


def install_sdk(
    asset: shared.Asset, destination: Path, temporary: Path, exe_name: str, *, hooks: shared.UpdateHooks | None = None
) -> None:
    """Install the SDK wheel into its own folder, so the shared venv stays as it is.

    pip writes console scripts beside the packages on Windows and into bin/ elsewhere, so the marker
      records whichever path this install produced: a launcher has to name the executable
    """
    which = which_executable if hooks is None or hooks.which is None else hooks.which
    uv = which("uv")
    if not uv:
        raise shared.UpdateError("uv is required to install the Loom SDK wheel")
    wheel = shared.download_asset(asset, temporary, hooks=hooks)
    staged = shared.staging_directory(temporary, prefix="loom-sdk-")
    shared.command_runner(hooks)(
        [
            uv,
            "pip",
            "install",
            "--python",
            str(project_cfg.VENV_PYTHON),
            "--target",
            str(staged),
            "--only-binary",
            ":all:",
            "--no-progress",
            str(wheel),
        ],
        check=True,
        timeout=300,
    )
    if not (staged / exe_name).is_file():
        raise shared.UpdateError(f"Loom SDK wheel does not install {exe_name}")
    console = next((path for path in sorted(staged.rglob(project_cfg.exe_name("loom-serve")))), None)
    installed = {"asset": asset["name"], "console_script": console.relative_to(staged).as_posix() if console else ""}
    (staged / "INSTALL.json").write_text(json.dumps(installed, indent=2) + "\n", encoding="utf-8")
    if hooks is not None and hooks.replace is not None:
        hooks.replace(staged, destination)
    else:
        shared.replace_installation(staged, destination)
