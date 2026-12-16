"""Single browser-open boundary. Live suites suppress UI windows with AI_NO_BROWSER."""

import os

from scripts.shared.platform import api as platform_api


def open_browser(url: str) -> bool:
    """Open a URL unless the current process is a non-interactive test run."""
    if os.environ.get("AI_NO_BROWSER") == "1":
        return False
    return platform_api.open_url(url)
