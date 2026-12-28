"""Authenticated, checksum-verified range fallback for catalog downloads."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import huggingface_hub

from scripts.config import project_config as project_cfg
from scripts.download.models.hub_sources import HubFile, require_downloadable
from scripts.shared.io.staleness import content_digest


@dataclass(frozen=True)
class RangeSeams:
    token: str | None = None
    url_for: Callable[..., str] | None = None
    metadata_for: Callable[..., Any] | None = None
    headers_for: Callable[..., dict[str, str]] | None = None
    session_get: Callable[[], Any] | None = None


class _RangeFetcher:
    """One authenticated request per contiguous chunk."""

    chunk_size = 32 * 1024**2

    def __init__(
        self,
        url: str,
        headers: dict[str, str],
        metadata: huggingface_hub.HfFileMetadata,
        session_get: Callable[[], Any],
    ) -> None:
        size = metadata.size
        if size is None:
            raise ValueError("Range fallback requires a file size")
        self.url = url
        self.headers = headers
        self.metadata = metadata
        self.size = size
        self._session_get = session_get

    def fetch(self, start: int) -> bytes:
        """Requests strips Authorization on cross-host redirects to signed storage URLs."""
        end = min(self.size, start + self.chunk_size) - 1
        response = self._session_get().get(
            self.url, headers={**self.headers, "Range": f"bytes={start}-{end}"}, timeout=(15.0, 60.0, 15.0, 15.0)
        )
        try:
            response.raise_for_status()
            expected = f"bytes {start}-{end}/{self.size}"
            if response.status_code != 206 or response.headers.get("Content-Range") != expected:
                raise ValueError("Unexpected range response; partial file preserved")
            data = response.content
            if len(data) != end - start + 1:
                raise ValueError("Incomplete range; partial file preserved")
            return data
        finally:
            response.close()


def _partial_target(destination: Path, partial: Path | None, size: int) -> tuple[Path, int]:
    if destination.exists():
        raise FileExistsError(f"Destination already exists; preserved: {destination}")
    resolved = partial or destination.with_suffix(destination.suffix + ".part")
    if resolved.resolve() == destination.resolve():
        raise ValueError("Partial and final destinations must differ")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    offset = resolved.stat().st_size if resolved.exists() else 0
    if offset > size:
        raise ValueError("Partial file exceeds expected size; preserved")
    return resolved, offset


def _verify_and_move(partial: Path, destination: Path, etag: str) -> None:
    if content_digest(partial) != etag:
        raise ValueError("SHA-256 mismatch; partial file preserved")
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial.rename(destination)
    print(f"[OK] SHA-256 verified: {destination}")


def download_ranges(
    source: HubFile, destination: Path, partial: Path | None = None, *, seams: RangeSeams | None = None
) -> None:
    require_downloadable(source)
    active = RangeSeams() if seams is None else seams
    token = (project_cfg.HF_TOKEN or False) if active.token is None else active.token
    url_for = huggingface_hub.hf_hub_url if active.url_for is None else active.url_for
    metadata_for = huggingface_hub.get_hf_file_metadata if active.metadata_for is None else active.metadata_for
    headers_for = huggingface_hub.utils.build_hf_headers if active.headers_for is None else active.headers_for
    session_get = huggingface_hub.utils.get_session if active.session_get is None else active.session_get
    url = url_for(source.repo_id, source.filename, revision=source.revision)
    metadata = metadata_for(url, token=token)
    if metadata.size is None or metadata.etag is None or len(metadata.etag) != 64:
        raise ValueError("Range fallback requires a file size and SHA-256 Hub ETag")
    partial, offset = _partial_target(destination, partial, metadata.size)
    fetcher = _RangeFetcher(url, headers_for(token=token), metadata, session_get)
    with partial.open("ab") as out, ThreadPoolExecutor(max_workers=4) as pool:
        while offset < metadata.size:
            starts = range(offset, min(metadata.size, offset + 4 * fetcher.chunk_size), fetcher.chunk_size)
            for data in pool.map(fetcher.fetch, starts):
                out.write(data)
                out.flush()
                offset += len(data)
            print(f"[DOWNLOAD] {offset}/{metadata.size} bytes ({offset / metadata.size:.1%})", flush=True)
    _verify_and_move(partial, destination, metadata.etag)
