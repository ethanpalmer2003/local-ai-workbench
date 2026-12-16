"""Linux desktop handoff."""

import webbrowser

__all__ = ["open_url"]


def open_url(url: str) -> bool:
    """Open a URL with the desktop browser."""
    return webbrowser.open(url)
