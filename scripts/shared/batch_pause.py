"""Decide whether a batch or shell entry waits for Enter before its terminal closes.

The local overlay carries two flags, both on by default: `batch.pause_always` keeps the window
visible after every run, and `batch.pause_on_error` keeps it open after a failed run. The helper
prints nothing: exit 0 means wait for Enter, exit 1 means close at once.
"""

import argparse
from collections.abc import Sequence

from scripts.config import local_overlay

PAUSE_ALWAYS_KEY = "batch.pause_always"
PAUSE_ON_ERROR_KEY = "batch.pause_on_error"


def pause_needed(exit_status: int, *, always: bool, on_error: bool) -> bool:
    """Whether the terminal waits for Enter after a run that ended with this status."""
    return always or (on_error and exit_status != 0)


def pause_settings() -> tuple[bool, bool]:
    """The pause_always and pause_on_error flags from the local overlay."""
    always = local_overlay.setting(PAUSE_ALWAYS_KEY, True)
    on_error = local_overlay.setting(PAUSE_ON_ERROR_KEY, True)
    return bool(always), bool(on_error)


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 when the terminal should wait for Enter after the given exit status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exit", type=int, default=0, help="exit status of the run that finished")
    args = parser.parse_args(argv)
    always, on_error = pause_settings()
    return 0 if pause_needed(args.exit, always=always, on_error=on_error) else 1


if __name__ == "__main__":
    raise SystemExit(main())
