"""Release decoding, version lookup and cooldown helpers for framework updates."""

import hashlib
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import requests

from src.config import project_config as project_cfg
from src.config.shared.adoption import age_days as _age_days
from src.config.shared.adoption import within_cooldown as _within_adoption
from src.download.frameworks import github
from src.download.frameworks import update_types as cfg
from src.download.frameworks.update_model import (
    VERSION_CACHE,
    Asset,
    Release,
    UpdateError,
    UpdateHooks,
    UpdateSummary,
    command_runner,
    json_fetcher,
)

RELEASE_PAGE_SIZE = 100
MAX_RELEASE_PAGES = 5


def report_rebuild(tool: cfg.ToolSpec, summary: UpdateSummary | None) -> None:
    if summary is None:
        print("[INFO] Status: UPSTREAM CHANGED; MANUAL MERGE/REBUILD REQUIRED")
    else:
        summary.record(tool, "manual_rebuild")


def report_source_build(tool: cfg.ToolSpec, summary: UpdateSummary | None) -> None:
    """A clean checkout the updater may fast-forward, still compiled by hand afterwards."""
    if summary is None:
        print("[INFO] Status: SOURCE UPDATE AVAILABLE; BUILD REQUIRED")
    else:
        summary.record(tool, "source_build", actionable=True)


def report_local_changes(tool: cfg.ToolSpec, summary: UpdateSummary | None) -> None:
    """Local edits would abort the pull. Report them instead of raising."""
    report_rebuild(tool, summary)
    print("[INFO] Status: LOCAL CHANGES NEED MERGING")


def decode_release(raw: object, where: str) -> Release:
    """Decode one GitHub release object, dropping assets that lack their name or URL."""
    if not isinstance(raw, dict):
        raise UpdateError(f"{where}: expected a JSON object")
    raw_assets = raw.get("assets")
    tag, published, prerelease = raw.get("tag_name"), raw.get("published_at"), raw.get("prerelease")
    if not isinstance(raw_assets, list) or not isinstance(tag, str) or not isinstance(published, str):
        raise UpdateError(f"{where}: release fields are malformed")
    if not isinstance(prerelease, bool):
        raise UpdateError(f"{where}: prerelease flag is malformed")
    assets: list[Asset] = []
    for entry in raw_assets:
        if not isinstance(entry, dict):
            continue
        name, url = entry.get("name"), entry.get("browser_download_url")
        if not isinstance(name, str) or not isinstance(url, str):
            continue
        asset: Asset = {"name": name, "browser_download_url": url}
        size = entry.get("size")
        if isinstance(size, int) and not isinstance(size, bool):
            asset["size"] = size
        digest = entry.get("digest")
        if "digest" in entry and (digest is None or isinstance(digest, str)):
            asset["digest"] = digest
        assets.append(asset)
    release: Release = {"assets": assets, "tag_name": tag, "published_at": published, "prerelease": prerelease}
    body = raw.get("body")
    if "body" in raw and (body is None or isinstance(body, str)):
        release["body"] = body
    return release


def release_candidates(tool: cfg.ToolSpec, raw_releases: object) -> list[Release]:
    """Decode the release response into the candidate list this tool type tracks."""
    if not isinstance(raw_releases, list):
        if tool.release_type == cfg.ReleaseType.PRERELEASE:
            raise UpdateError(f"{tool.name}: release list is malformed")
        return [decode_release(raw_releases, tool.name)]
    decoded = [decode_release(raw, tool.name) for raw in raw_releases if isinstance(raw, dict)]
    if tool.release_type == cfg.ReleaseType.PRERELEASE:
        return [release for release in decoded if release["prerelease"]]
    return [release for release in decoded if not release["prerelease"]]


def raw_release_pages(tool: cfg.ToolSpec, *, hooks: UpdateHooks | None = None) -> Iterator[list[dict[str, Any]]]:
    """GitHub release pages in newest-first order, stopping after a short page."""
    if tool.repo is None:
        raise UpdateError(f"Tool {tool.name} is missing release configuration")
    fetch_json = json_fetcher(hooks)
    for page in range(1, MAX_RELEASE_PAGES + 1):
        raw = fetch_json(
            f"{github.API}/repos/{tool.repo}/releases", params={"per_page": str(RELEASE_PAGE_SIZE), "page": str(page)}
        )
        if isinstance(raw, dict):
            yield [raw]
            break
        if not isinstance(raw, list):
            raise UpdateError(f"{tool.name}: release list is malformed")
        yield [entry for entry in raw if isinstance(entry, dict)]
        if len(raw) < RELEASE_PAGE_SIZE:
            break


def release_pages(tool: cfg.ToolSpec, *, hooks: UpdateHooks | None = None) -> Iterator[list[Release]]:
    """Decoded release pages filtered to the tool's tracked release channel."""
    for raw_page in raw_release_pages(tool, hooks=hooks):
        candidates = release_candidates(tool, raw_page)
        if candidates:
            yield candidates


def matching_asset(release: Release, pattern: str) -> Asset | None:
    """The first release asset whose filename matches the tool's platform pattern."""
    return next((asset for asset in release["assets"] if re.search(pattern, asset["name"])), None)


def release_asset(release: Release, pattern: str, *, label: str | None = None) -> Asset:
    """One required release asset, or an update error naming the release and pattern."""
    asset = matching_asset(release, pattern)
    if asset is None:
        source = release["tag_name"] if label is None else label
        raise UpdateError(f"{source} has no asset matching {pattern}")
    return asset


def _release_assets(release: Release, required: tuple[str, ...]) -> tuple[Asset, ...] | None:
    selected: list[Asset] = []
    for pattern in required:
        asset = matching_asset(release, pattern)
        if asset is None:
            return None
        selected.append(asset)
    return tuple(selected)


class ReleaseMatch(NamedTuple):
    newest: Release | None
    first: tuple[Release, tuple[Asset, ...]] | None
    chosen: tuple[Release, tuple[Asset, ...]] | None


class PreferredReleaseMatch(NamedTuple):
    newest: Release | None
    first: tuple[Release, Asset, str] | None
    chosen: tuple[Release, Asset, str] | None


def _release_match(tool: cfg.ToolSpec, required: tuple[str, ...], *, hooks: UpdateHooks | None) -> ReleaseMatch:
    newest: Release | None = None
    first_match: tuple[Release, tuple[Asset, ...]] | None = None
    for page in release_pages(tool, hooks=hooks):
        if newest is None:
            newest = page[0]
        for release in page:
            assets = _release_assets(release, required)
            if assets is None:
                continue
            if first_match is None:
                first_match = (release, assets)
            if not within_cooldown(tool, release["published_at"]):
                return ReleaseMatch(newest, first_match, (release, assets))
    return ReleaseMatch(newest, first_match, None)


def select_release_assets(
    tool: cfg.ToolSpec, patterns: tuple[str, ...], *, hooks: UpdateHooks | None = None
) -> tuple[Release, tuple[Asset, ...]]:
    """Newest release carrying every pattern outside cooldown, else the newest complete match."""
    if tool.repo is None:
        raise UpdateError(f"Tool {tool.name} is missing release configuration")
    required = tuple(pattern for pattern in patterns if pattern)
    if not required:
        raise UpdateError(f"Tool {tool.name} is missing release configuration")
    newest, first_match, chosen = _release_match(tool, required, hooks=hooks)
    if first_match is None:
        label = "Pattern" if len(required) == 1 else "Patterns"
        raise UpdateError(f"Asset not found. {label}: {', '.join(required)}")
    release, assets = chosen if chosen is not None else first_match
    if newest is not None and release is not newest:
        print(
            f"[INFO] Status: {newest['tag_name']} is not eligible or lacks matching assets; using {release['tag_name']}"
        )
    return release, assets


def _preferred_asset(release: Release, patterns: tuple[str, ...]) -> tuple[Asset, str] | None:
    for pattern in patterns:
        asset = matching_asset(release, pattern)
        if asset is not None:
            return asset, pattern
    return None


def _preferred_release_match(
    tool: cfg.ToolSpec, patterns: tuple[str, ...], *, hooks: UpdateHooks | None
) -> PreferredReleaseMatch:
    newest: Release | None = None
    first_match: tuple[Release, Asset, str] | None = None
    chosen: tuple[Release, Asset, str] | None = None
    for page in release_pages(tool, hooks=hooks):
        if newest is None:
            newest = page[0]
        for release in page:
            matched = _preferred_asset(release, patterns)
            if matched is None:
                continue
            asset, pattern = matched
            if first_match is None:
                first_match = (release, asset, pattern)
            if not within_cooldown(tool, release["published_at"]):
                chosen = (release, asset, pattern)
                break
        if chosen is not None:
            break
    return PreferredReleaseMatch(newest, first_match, chosen)


def get_release(tool: cfg.ToolSpec, *, hooks: UpdateHooks | None = None) -> tuple[Release, Asset]:
    """Newest matching release outside the cooldown window, preferring the first matching asset pattern."""
    if tool.asset_pattern is None:
        raise UpdateError(f"Tool {tool.name} is missing release configuration")
    patterns = (tool.asset_pattern, *tool.asset_pattern_fallbacks)
    newest, first_match, chosen = _preferred_release_match(tool, patterns, hooks=hooks)
    if first_match is None:
        raise UpdateError(f"Asset not found. Patterns: {', '.join(patterns)}")
    release, asset, pattern = chosen if chosen is not None else first_match
    if newest is not None and release is not newest:
        print(
            f"[INFO] Status: {newest['tag_name']} is not eligible or lacks matching assets; using {release['tag_name']}"
        )
    if pattern != patterns[0]:
        print(f"[INFO] Status: no asset matching {patterns[0]}; using fallback {pattern}")
    return release, asset


def version_cache(hooks: UpdateHooks | None = None) -> dict[str, dict[str, object]]:
    path = VERSION_CACHE if hooks is None or hooks.version_cache is None else hooks.version_cache
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {key: value for key, value in payload.items() if isinstance(value, dict)}


def save_version_cache(cache: dict[str, dict[str, object]], hooks: UpdateHooks | None = None) -> None:
    """a cache that cannot be written only costs the next check's startup time."""
    path = VERSION_CACHE if hooks is None or hooks.version_cache is None else hooks.version_cache
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def get_local_version(tool: cfg.ToolSpec, exe: Path, *, hooks: UpdateHooks | None = None) -> str | None:
    if not exe.exists():
        print("[INFO] Local: NOT FOUND")
        return None

    try:
        stat = exe.stat()
    except OSError:
        stat = None
    key = str(exe.resolve()) if stat is not None else None
    if stat is not None and key is not None:
        cached = version_cache(hooks).get(key)
        if (
            cached
            and cached.get("mtime_ns") == stat.st_mtime_ns
            and cached.get("size") == stat.st_size
            and cached.get("regex") == tool.version_regex
            and cached.get("prefix") == tool.version_prefix
        ):
            version = cached.get("version")
            return str(version) if version else None

    env = os.environ.copy()
    env["TEMP"] = env["TMP"] = str(project_cfg.component("shared").cache_dir / "framework_updates")
    result = command_runner(hooks)(
        [str(exe), "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=30
    )
    text = result.stdout + result.stderr

    print(text.strip())
    if tool.version_regex:
        m = re.search(tool.version_regex, text)
        if m:
            version = f"{tool.version_prefix}{m.group(1)}"
            if stat is not None and key is not None:
                cache = version_cache(hooks)
                cache[key] = {
                    "mtime_ns": stat.st_mtime_ns,
                    "size": stat.st_size,
                    "regex": tool.version_regex,
                    "prefix": tool.version_prefix,
                    "version": version,
                }
                save_version_cache(cache, hooks)
            return version
    return None


def download_asset(asset: Asset, tmp_dir: Path, *, hooks: UpdateHooks | None = None) -> Path:
    dest_file = tmp_dir / asset["name"]
    tmp_dir.mkdir(parents=True, exist_ok=True)
    get = requests.get if hooks is None or hooks.http_get is None else hooks.http_get
    resp = get(asset["browser_download_url"], stream=True, timeout=60)
    resp.raise_for_status()
    with open(dest_file, "wb") as f:
        for chunk in resp.iter_content(chunk_size=1 << 20):
            f.write(chunk)
    digest = asset.get("digest")
    if digest and digest.startswith("sha256:"):
        with dest_file.open("rb") as downloaded:
            actual_digest = hashlib.file_digest(downloaded, "sha256").hexdigest()
        if actual_digest != digest.removeprefix("sha256:"):
            raise UpdateError(f"Downloaded asset checksum mismatch: {asset['name']}")
    return dest_file


def within_cooldown(tool: cfg.ToolSpec, published_at: str) -> bool:
    """Whether a release stamp is inside the tool's cooldown window."""
    return _within_adoption(published_at, tool.cooldown_days)


def release_too_young(tool: cfg.ToolSpec, published_at: str) -> bool:
    """True inside the tool's cooldown window. An unparsable stamp never defers an update."""
    if not within_cooldown(tool, published_at):
        return False
    age_days = _age_days(published_at)
    print(f"[INFO] {tool.name}: release is {age_days:.1f}d old, cooldown {tool.cooldown_days}d; deferred")
    return True


def commit_stamp(entry: dict[str, Any]) -> str:
    """The committer date of one API commit entry, author date as fallback."""
    commit = entry.get("commit") or {}
    for role in ("committer", "author"):
        stamp = (commit.get(role) or {}).get("date")
        if stamp:
            return str(stamp)
    return ""


def aged_commit(tool: cfg.ToolSpec, entries: list[dict[str, Any]]) -> str | None:
    """Newest listed commit at least cooldown_days old, so a moving branch still updates, at a lag.

    An entry with no parseable stamp counts as aged: no evidence of youth, no deferral. None when every listed commit
    is inside the window.
    """
    for entry in entries:
        if not within_cooldown(tool, commit_stamp(entry)):
            return str(entry["sha"])
    return None


def commit_entries(payload: object, tool_name: str, repo: str | None) -> list[dict[str, Any]]:
    """The commits-list payload as entries. a single-commit object wraps as one entry for test doubles."""
    entries = payload if isinstance(payload, list) else [payload] if isinstance(payload, dict) else []
    if not entries or not all(isinstance(entry, dict) and "sha" in entry for entry in entries):
        raise UpdateError(f"{tool_name}: commit response for {repo} carries no commits")
    return entries


def branch_commits(tool: cfg.ToolSpec, *, hooks: UpdateHooks | None = None) -> list[dict[str, Any]]:
    """Newest-first commits on the tool's branch, one API page."""
    payload = json_fetcher(hooks)(f"{github.API}/repos/{tool.repo}/commits?sha={tool.branch}&per_page=100")
    return commit_entries(payload, tool.name, tool.repo)
