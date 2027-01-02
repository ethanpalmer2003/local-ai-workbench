"""Ubuntu release identity for host-aware Linux release asset selection."""

import re
from pathlib import Path

OS_RELEASE_PATH = Path("/etc/os-release")
UPSTREAM_LSB_RELEASE_PATH = Path("/etc/upstream-release/lsb-release")
_RELEASE_PATTERN = re.compile(r"\d{2}\.\d{2}")


def _fields(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def ubuntu_release_version(
    *, os_release: Path = OS_RELEASE_PATH, upstream_lsb_release: Path = UPSTREAM_LSB_RELEASE_PATH
) -> str | None:
    """The Ubuntu release this Linux host follows, such as 26.04 on Linux Mint 27."""
    upstream = _fields(upstream_lsb_release)
    if upstream.get("DISTRIB_ID", "").casefold() == "ubuntu":
        release = upstream.get("DISTRIB_RELEASE", "")
        if _RELEASE_PATTERN.fullmatch(release):
            return release
    values = _fields(os_release)
    identifier = values.get("ID", "").casefold()
    family = values.get("ID_LIKE", "").casefold().split()
    if identifier == "ubuntu" or "ubuntu" in family:
        release = values.get("VERSION_ID", "")
        if _RELEASE_PATTERN.fullmatch(release):
            return release
    return None
