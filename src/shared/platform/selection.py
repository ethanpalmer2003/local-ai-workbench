"""The one host-target selection: Windows 11 and Linux Ubuntu/Mint only."""

import sys
from typing import Final

SUPPORTED_TARGETS: Final[dict[str, str]] = {"windows": "Windows 11", "linux": "Linux Ubuntu/Mint"}
WINDOWS_PLATFORM = "win32"
LINUX_PLATFORM = "linux"


class UnsupportedPlatformError(RuntimeError):
    """Raised when the host is outside the supported Windows and Linux targets."""


def python_platform() -> str:
    """The Python platform string recorded in evidence."""
    return sys.platform


def current_target(platform_value: str | None = None) -> str:
    """Return `windows` or `linux`, refusing every other operating system."""
    value = python_platform() if platform_value is None else platform_value
    if value == WINDOWS_PLATFORM:
        return "windows"
    if value.startswith(LINUX_PLATFORM):
        return "linux"
    supported = ", ".join(SUPPORTED_TARGETS.values())
    raise UnsupportedPlatformError(f"Unsupported host platform {value!r}; supported targets are {supported}")


TARGET = current_target()
IS_WINDOWS = TARGET == "windows"
