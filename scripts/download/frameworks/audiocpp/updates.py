"""AudioCpp release catalog entries."""

import shutil
import subprocess
from importlib import import_module
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import update_shared as shared
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec
from scripts.shared.tables import render_fields

TOOLS = [
    # upstream published Windows release assets only through the releases checked on 2026-12-10.
    #   A Linux AudioCpp needs a source build path, so both entries defer off Windows
    ToolSpec(
        "audiocpp/vulkan",
        project_cfg.exe_name("audiocpp_server"),
        ReleaseType.DATE,
        repo="0xShug0/audio.cpp",
        # If the default Vulkan build fails on this CPU, switch to the portable asset pattern.
        asset_pattern=r"audio-.*-bin-windows-x64-vulkan\.zip$",
        in_use=project_cfg.IS_WINDOWS,
        deferred_reason=None if project_cfg.IS_WINDOWS else "upstream publishes Windows release assets only",
    ),
    ToolSpec(
        "audiocpp/rocm",
        project_cfg.exe_name("audiocpp_server"),
        ReleaseType.DATE,
        repo="0xShug0/audio.cpp",
        # the rocblas variant bundles the rocBLAS kernels this GPU needs. The plain -test zip omits them
        asset_pattern=r"^audio-.*-bin-windows-x64-rocm[\d.]+-rocblas-test\.zip$",
        in_use=project_cfg.IS_WINDOWS,
        deferred_reason=None if project_cfg.IS_WINDOWS else "upstream publishes Windows release assets only",
    ),
    ToolSpec(
        "audiocpp/additions/espeak-ng",
        "eSpeak NG/libespeak-ng.dll",
        ReleaseType.DATE,
        repo="espeak-ng/espeak-ng",
        # the project publishes one Windows package. Msiexec unpacks it without installing anything
        asset_pattern=r"^espeak-ng\.msi$",
        in_use=project_cfg.IS_WINDOWS,
        deferred_reason=None
        if project_cfg.IS_WINDOWS
        else "the MSI unpack is Windows-only. Linux uses the system eSpeak NG package",
    ),
    ToolSpec(
        "audiocpp/additions/mecab",
        "libmecab.dll",
        ReleaseType.PYPI,
        package="mecab-python3",
        in_use=project_cfg.IS_WINDOWS,
        deferred_reason=None if project_cfg.IS_WINDOWS else "portable provisioning reads the Windows wheel only",
    ),
]


def extract_espeak(asset: shared.Asset, destination: Path, temporary: Path, _exe: str) -> None:
    """Unpack eSpeak NG's MSI and keep the DLL and its data, which is what AudioCpp loads."""
    package = shared.download_asset(asset, temporary)
    extracted = temporary / "espeak"
    extracted.mkdir()
    result = subprocess.run(
        ["msiexec.exe", "/a", str(package), "/qn", f"TARGETDIR={extracted}"],
        capture_output=True,
        text=True,
        check=False,
    )
    source = extracted / "eSpeak NG"
    if result.returncode != 0 or not (source / "libespeak-ng.dll").is_file():
        raise shared.UpdateError(f"eSpeak NG did not unpack a usable DLL (msiexec {result.returncode}): {source}")
    installed = destination / "eSpeak NG"
    if installed.is_dir():
        shared.archive_path(installed, project_cfg.FRAMEWORKS_DIR)
    shutil.copytree(source, installed)


def process_pypi(
    tool: ToolSpec, destination: Path, temporary: Path, check_only: bool, summary: shared.UpdateSummary | None
) -> None:
    """Compare a PyPI distribution's newest Windows wheel with the version recorded here."""
    setup_mecab = import_module("scripts.download.frameworks.audiocpp.setup_mecab")
    version, wheel = setup_mecab.latest_wheel(tool.package or "")
    installed = setup_mecab.installed_version(destination)
    print(render_fields((("Local version", installed or "NOT INSTALLED"), ("Latest version", version))))
    needed = installed != version
    if summary is not None:
        summary.record(tool, "available" if needed else "current")
    if not needed:
        print("[INFO] Status: UP TO DATE")
        return
    print("[INFO] Status: UPDATE AVAILABLE")
    if not check_only:
        setup_mecab.install(wheel, destination, version)
        print("[INFO] Status: UPDATED")
