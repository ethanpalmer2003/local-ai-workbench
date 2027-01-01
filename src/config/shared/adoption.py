"""One aged-adoption window for every updater: nothing younger than COOLDOWN_DAYS installs.

Catalog entries may override their own `cooldown_days` for a narrower niche, but every default and
every updater reads the window from here. Registry versions are chosen as the newest version whose
publication time is at least the window old. An unparsable or missing stamp counts as aged, except
for registry version maps where absence of publication history cannot prove age.
"""

import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

COOLDOWN_DAYS = 3
VERSION = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?")


def age_days(stamp: str | datetime | None, *, now: datetime | None = None) -> float | None:
    """Age in days of an ISO stamp or datetime. None when absent or unparsable."""
    if isinstance(stamp, datetime):
        parsed = stamp
    elif isinstance(stamp, str) and stamp.strip():
        try:
            parsed = datetime.fromisoformat(stamp.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    current = datetime.now(UTC) if now is None else now
    return (current - parsed).total_seconds() / 86400


def within_cooldown(stamp: str | datetime | None, days: int = COOLDOWN_DAYS, *, now: datetime | None = None) -> bool:
    """Whether a publication stamp sits inside the aged-adoption window."""
    if days <= 0:
        return False
    age = age_days(stamp, now=now)
    return age is not None and age < days


def cutoff_iso(days: int = COOLDOWN_DAYS, *, now: datetime | None = None) -> str:
    """The UTC ISO timestamp before which registry uploads are eligible."""
    current = datetime.now(UTC) if now is None else now
    return (current - timedelta(days=days)).isoformat().replace("+00:00", "Z")


def exclude_newer_days(days: int = COOLDOWN_DAYS) -> str:
    """The relative window uv's `--exclude-newer` accepts."""
    return f"{days} days"


def version_key(text: str) -> tuple[int, ...] | None:
    """Numeric release ordering for registry version maps."""
    match = VERSION.search(text.lstrip("v"))
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2) or 0), int(match.group(3) or 0))


def aged_pypi_version(payload: object, days: int = COOLDOWN_DAYS, *, now: datetime | None = None) -> str | None:
    """Newest PyPI release with every file uploaded outside the window."""
    if not isinstance(payload, Mapping):
        return None
    releases = payload.get("releases")
    if not isinstance(releases, Mapping):
        return None
    candidates: list[tuple[tuple[int, ...], str]] = []
    for version, files in releases.items():
        key = version_key(str(version))
        if key is None:
            continue
        stamps = (
            [item.get("upload_time_iso_8601") or item.get("upload_time") for item in files if isinstance(item, Mapping)]
            if isinstance(files, list)
            else []
        )
        latest = max((stamp for stamp in stamps if isinstance(stamp, str)), default=None)
        if within_cooldown(latest, days, now=now):
            continue
        candidates.append((key, str(version)))
    return max(candidates)[1] if candidates else None


def aged_npm_version(payload: object, days: int = COOLDOWN_DAYS, *, now: datetime | None = None) -> str | None:
    """Newest npm version whose registry time-map stamp is outside the window."""
    if not isinstance(payload, Mapping):
        return None
    times = payload.get("time")
    if not isinstance(times, Mapping):
        return None
    versions = payload.get("versions")
    names = list(versions) if isinstance(versions, Mapping) else list(times)
    candidates: list[tuple[tuple[int, ...], str]] = []
    for version in names:
        key = version_key(str(version))
        stamp = times.get(version)
        if key is None or not isinstance(stamp, str):
            continue
        if within_cooldown(stamp, days, now=now):
            continue
        candidates.append((key, str(version)))
    return max(candidates)[1] if candidates else None


def newest_version(payload: object) -> str | None:
    """The newest npm version by registry metadata, ignoring its age."""
    if not isinstance(payload, Mapping):
        return None
    info = payload.get("info")
    if isinstance(info, Mapping) and info.get("version"):
        return str(info["version"])
    versions = payload.get("versions")
    names = list(versions) if isinstance(versions, Mapping) else []
    candidates = [(version_key(str(name)), str(name)) for name in names]
    valid = [item for item in candidates if item[0] is not None]
    return max(valid)[1] if valid else None
