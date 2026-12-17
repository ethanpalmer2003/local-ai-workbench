"""Single browser-open boundary. Live suites suppress UI windows with AI_NO_BROWSER."""

import os
from collections.abc import Callable

from scripts.shared.platform import api as platform_api


def open_browser(url: str, *, opener: Callable[[str], bool] | None = None) -> bool:
    """Open a URL unless the current process is a non-interactive test run."""
    if os.environ.get("AI_NO_BROWSER") == "1":
        return False
    open_url = platform_api.open_url if opener is None else opener
    return open_url(url)
