"""AudioCpp release catalog entries.

upstream published Windows release assets only through the releases checked on 2026-12-10.
  A Linux AudioCpp needs a source build path, so both entries defer off Windows

If the default Vulkan build fails on this CPU, switch to the portable asset pattern.
the rocblas variant bundles the rocBLAS kernels this GPU needs. The plain -test zip omits them
the project publishes one Windows package. Msiexec unpacks it without installing anything
"""

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import update_shared as shared
from scripts.download.frameworks.speech.both.audiocpp import setup_mecab
from scripts.download.frameworks.update_types import ReleaseType, ToolSpec
from scripts.shared.platform import api as platform_api
from scripts.shared.tables import render_fields

_SPEC = platform_api.target_module("scripts.download.frameworks", "download_specs").AUDIOCPP

TOOLS = [
    ToolSpec(
        "speech/both/audiocpp/vulkan",
        project_cfg.exe_name("audiocpp_server"),
        ReleaseType.DATE,
        repo="0xShug0/audio.cpp",
        asset_pattern=_SPEC["vulkan_asset"],
        in_use=_SPEC["in_use"],
        deferred_reason=_SPEC["deferred_release"],
    ),
    ToolSpec(
        "speech/both/audiocpp/rocm",
        project_cfg.exe_name("audiocpp_server"),
        ReleaseType.DATE,
        repo="0xShug0/audio.cpp",
        asset_pattern=_SPEC["rocm_asset"],
        in_use=_SPEC["in_use"],
        deferred_reason=_SPEC["deferred_release"],
    ),
    ToolSpec(
        "speech/both/audiocpp/additions/espeak-ng",
        _SPEC["espeak_exe"],
        ReleaseType.DATE,
        repo="espeak-ng/espeak-ng",
        asset_pattern=_SPEC["espeak_asset"],
        in_use=_SPEC["in_use"],
        deferred_reason=_SPEC["deferred_espeak"],
    ),
    ToolSpec(
        "speech/both/audiocpp/additions/mecab",
        _SPEC["mecab_exe"],
        ReleaseType.PYPI,
        package="mecab-python3",
        in_use=_SPEC["in_use"],
        deferred_reason=_SPEC["deferred_mecab"],
    ),
]


def extract_espeak(
    asset: shared.Asset,
    destination: Path,
    temporary: Path,
    _exe: str,
    *,
    download: Callable[[shared.Asset, Path], Path] | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    archive: Callable[..., Path | None] | None = None,
    frameworks_dir: Path | None = None,
    base_dir: Path | None = None,
) -> None:
    """Unpack eSpeak NG's MSI and keep the DLL and its data, which is what AudioCpp loads."""
    fetch = shared.download_asset if download is None else download
    execute = subprocess.run if runner is None else runner
    archive_old = shared.archive_path if archive is None else archive
    root = project_cfg.FRAMEWORKS_DIR if frameworks_dir is None else frameworks_dir
    package = fetch(asset, temporary)
    extracted = temporary / "espeak"
    extracted.mkdir()
    result = execute(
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
        if base_dir is None:
            archive_old(installed, root)
        else:
            archive_old(installed, root, base_dir=base_dir)
    shutil.copytree(source, installed)


class MecabBackend(Protocol):
    def latest_wheel(self, package: str) -> tuple[str, str]: ...

    def installed_version(self, root: Path) -> str | None: ...

    def install(self, wheel_url: str, root: Path, version: str) -> None: ...


def process_pypi(
    tool: ToolSpec,
    destination: Path,
    temporary: Path,
    check_only: bool,
    summary: shared.UpdateSummary | None,
    *,
    backend: MecabBackend | None = None,
) -> None:
    """Compare a PyPI distribution's newest Windows wheel with the version recorded here."""
    mecab: MecabBackend = setup_mecab if backend is None else backend
    version, wheel = mecab.latest_wheel(tool.package or "")
    installed = mecab.installed_version(destination)
    print(render_fields((("Local version", installed or "NOT INSTALLED"), ("Latest version", version))))
    needed = installed != version
    if summary is not None:
        summary.record(tool, "available" if needed else "current")
    if not needed:
        print("[INFO] Status: UP TO DATE")
        return
    print("[INFO] Status: UPDATE AVAILABLE")
    if not check_only:
        mecab.install(wheel, destination, version)
        print("[INFO] Status: UPDATED")
