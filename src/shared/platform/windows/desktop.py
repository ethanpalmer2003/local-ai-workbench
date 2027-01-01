"""Windows desktop handoff."""

import os

__all__ = ["open_url"]


def open_url(url: str) -> bool:
    """Open a URL with the Windows shell."""
    os.startfile(url)
    return True
