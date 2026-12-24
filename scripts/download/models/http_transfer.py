"""Checksum-required HTTPS downloads for curated non-Hub model assets."""

import hashlib
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests


def civitai_headers() -> dict[str, str]:
    """Bearer header from the one env reader for the Civitai token."""
    token = os.environ.get("CIVITAI_TOKEN", "")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _auth_headers(url: str) -> dict[str, str]:
    """Bearer header for hosts that require a token from the environment file."""
    return civitai_headers() if urlparse(url).hostname == "civitai.com" else {}


def download_verified(
    url: str, destination: Path, checksum: str | None, *, getter: Callable[..., Any] | None = None
) -> None:
    if not url.startswith("https://") or not re.fullmatch(r"[a-f0-9]{64}", checksum or ""):
        raise ValueError("Non-Hub assets require an HTTPS source and a pinned SHA256")
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    get = requests.get if getter is None else getter
    with get(url, stream=True, timeout=60, headers=_auth_headers(url)) as response:
        response.raise_for_status()
        if not response.url.startswith("https://"):
            raise ValueError("Refusing an insecure download redirect")
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=destination.parent, prefix=destination.name + ".", suffix=".part", delete=False
        ) as partial:
            for chunk in response.iter_content(chunk_size=1 << 20):
                partial.write(chunk)
                digest.update(chunk)
    staged = Path(partial.name)
    if digest.hexdigest() != checksum:
        raise ValueError(f"SHA256 mismatch; partial download preserved: {staged}")
    if destination.exists():
        raise FileExistsError(f"Destination appeared during download; verified partial preserved: {staged}")
    staged.rename(destination)
    print(f"[OK] SHA256 verified: {destination}")
