"""Unpack the Windows eSpeak NG MSI and keep the DLL and its data, which is what AudioCpp loads."""

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.download.frameworks import update_shared as shared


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
