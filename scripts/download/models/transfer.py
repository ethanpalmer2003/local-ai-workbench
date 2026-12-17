"""One place for model file transfers: the Hub client, staged per model.

Every attempt uses a freshly recreated `.hub-<model>` staging folder, so a lock left behind by a
crashed run cannot block the next transfer. The staged file is checked against the expected size and
only then moved into place.
transfer sizes are unknown before the request, and a catalog or single repo is minutes of download
"""

import hashlib
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import huggingface_hub

from scripts.config import project_config as project_cfg
from scripts.config.models.types import ModelDownload
from scripts.download.models.hub_sources import parse_url

DOWNLOAD_SECONDS = 600


def _staging_dir(model: ModelDownload, destination: Path | None = None) -> Path:
    target = model.path if destination is None else destination
    return target.parent / f".hub-{target.stem}"


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _verify(path: Path, model: ModelDownload, expected: int | None = None) -> None:
    """A staged file must match its size and its recorded digest before it can replace anything.

    The catalog's `sha256` is the only proof that a transfer completed as published. The Hub client does
    not check it for us, so a truncated or corrupted download would otherwise be moved into place as if
    complete. An entry without a recorded digest keeps the size check alone.
    """
    size = path.stat().st_size
    if expected and size != expected:
        raise RuntimeError(f"downloaded {size} bytes, expected {expected}")
    recorded = (model.sha256 or "").lower()
    if not recorded:
        return
    actual = file_digest(path)
    if actual != recorded:
        raise RuntimeError(f"SHA-256 mismatch for {path}: expected {recorded}, got {actual}; file not moved")


@dataclass(frozen=True)
class TransferOptions:
    destination: Path | None = None
    downloader: Callable[..., str | Path] | None = None


def _fetch(model: ModelDownload, expected: int | None, options: TransferOptions) -> Path:
    source = parse_url(str(model.url))
    staging = _staging_dir(model, options.destination)
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    download_file = huggingface_hub.hf_hub_download if options.downloader is None else options.downloader
    downloaded = Path(
        download_file(
            repo_id=source.repo_id,
            filename=source.filename,
            revision=source.revision,
            token=project_cfg.HF_TOKEN,
            local_dir=str(staging),
        )
    )
    _verify(downloaded, model, expected)
    return downloaded


def fetch(
    model: ModelDownload,
    expected: int | None = None,
    *,
    destination: Path | None = None,
    downloader: Callable[..., str | Path] | None = None,
) -> Path:
    """Download into a clean staging folder and return the staged, verified file."""
    return _fetch(model, expected, TransferOptions(destination, downloader))


def commit(part: Path, destination: Path) -> None:
    part.replace(destination)
    if part.parent.name.startswith(".hub-"):
        shutil.rmtree(part.parent, ignore_errors=True)


def download(model: ModelDownload, expected: int | None = None, *, options: TransferOptions | None = None) -> Path:
    """Fetch a complete file and move it to its catalog path."""
    active = TransferOptions() if options is None else options
    target = model.path if active.destination is None else active.destination
    commit(_fetch(model, expected, active), target)
    return target
