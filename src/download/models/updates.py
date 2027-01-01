"""Report stale sources and newer releases for catalog models.

Read-only: compares each entry's pinned Hugging Face file with the repository, and looks for a higher
version token in the same family. A replacement stays an explicit `model_admin remove --to` step.
"""

import argparse
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, NamedTuple, Protocol

import huggingface_hub
from huggingface_hub import ModelInfo

from src.config import project_config as project_cfg
from src.config.models.catalog import MODELS as MODELS
from src.config.models.types import ModelDownload as ModelDownload
from src.config.shared import memory_units
from src.config.shared.adoption import COOLDOWN_DAYS, within_cooldown
from src.download.models.hub_sources import parse_url
from src.shared.io.staleness import content_digest
from src.shared.tables import render_table

RELEASE = re.compile(r"^(?P<stem>.+?)-v(?P<version>\d+(?:\.\d+)*)(?:-GGUF)?$")
FILE_VERSION = re.compile(r"-v(\d+(?:\.\d+)*)(?=[-_.])", re.IGNORECASE)
LIMIT = 30


class Hub(Protocol):
    def model_info(self, repo_id: str, *, revision: str | None = None, files_metadata: bool = False) -> "ModelInfo": ...

    def list_models(self, *, search: str, limit: int) -> "Iterable[ModelInfo]": ...

    def list_repo_files(self, repo_id: str, *, revision: str | None = None) -> list[str]: ...


@dataclass
class Row:
    label: str
    source: str
    installed: str
    upstream: str
    newer: str
    upstream_bytes: int | None = None


def _size(value: int | None) -> str:
    return memory_units.format_memory(value, decimals=1) if value else "-"


class Release(NamedTuple):
    """A family stem and its parsed version numbers."""

    stem: str
    version: tuple[int, ...]


def _release(repo_id: str) -> Release | None:
    """A versioned release repository: `.../Family-v1.2-GGUF` -> ('Family', (1, 2))."""
    match = RELEASE.match(repo_id.rsplit("/", 1)[-1])
    if not match:
        return None
    return Release(match.group("stem"), tuple(int(part) for part in match.group("version").split(".")))


def _release_aged(repo: object, days: int) -> bool:
    """A release repository is aged when its recorded update date is outside the window."""
    stamp = getattr(repo, "last_modified", None) or getattr(repo, "created_at", None)
    if isinstance(stamp, (str, datetime)):
        return not within_cooldown(stamp, days)
    return True


def latest_release(api: Hub, repo_id: str, days: int = COOLDOWN_DAYS) -> tuple[str, str] | None:
    """The newest higher release repository outside the cooldown window, as (repo_id, version).

    - a search failure only loses the hint, never a finding
    """
    release = _release(repo_id)
    if release is None:
        return None
    stem, current = release
    try:
        repos = list(api.list_models(search=stem, limit=LIMIT))
    except Exception:
        return None
    best: tuple[tuple[int, ...], str] | None = None
    for repo in repos:
        other = _release(repo.id)
        if other is None or other[0] != stem or other[1] <= current:
            continue
        if not _release_aged(repo, days):
            continue
        if best is None or other[1] > best[0]:
            best = (other[1], repo.id)
    if best is None:
        return None
    return best[1], ".".join(str(part) for part in best[0])


def _newer(api: Hub, repo_id: str, days: int = COOLDOWN_DAYS) -> str:
    """The highest aged release version above the pinned one for the same family, if any."""
    found = latest_release(api, repo_id, days)
    return found[1] if found else ""


def _installed(model: ModelDownload) -> int | None:
    try:
        return model.path.stat().st_size
    except OSError:
        return None


def _pinned(api: Hub, model: ModelDownload) -> tuple[Any, Any] | None:
    """- an unreachable repository is reported, not raised."""
    if not model.url or not model.url.startswith("https://huggingface.co/"):
        return None
    source = parse_url(model.url)
    try:
        info = api.model_info(source.repo_id, revision=source.revision, files_metadata=True)
    except Exception:
        return None
    sibling = next((item for item in info.siblings or [] if item.rfilename == source.filename), None)
    return sibling, source


def _lfs_digest(sibling: object) -> str | None:
    """The sha256 of an LFS object. The Hub client names it `sha256`, older releases `oid`."""
    lfs = getattr(sibling, "lfs", None)
    if lfs is None:
        return None
    return getattr(lfs, "sha256", None) or getattr(lfs, "oid", None)


def upstream_digest(model: ModelDownload, api: Hub) -> str | None:
    """The sha256 the Hub publishes for the pinned file, or None when it publishes none."""
    pinned = _pinned(api, model)
    if pinned is None:
        return None
    sibling, _source = pinned
    return _lfs_digest(sibling)


def check(
    model: ModelDownload,
    api: Hub,
    verify: bool = False,
    *,
    pinned_fn: Callable[[Hub, ModelDownload], tuple[Any, Any] | None] | None = None,
) -> Row:
    installed = _installed(model)
    label, size = model.label, _size(installed)
    lookup = _pinned if pinned_fn is None else pinned_fn
    pinned = lookup(api, model)
    if not model.url:
        return Row(label, "no url", size, "-", "")
    if pinned is None:
        return Row(label, "unreachable", size, "-", "")
    sibling, source = pinned
    newer = _newer(api, source.repo_id, getattr(model, "cooldown_days", COOLDOWN_DAYS))
    if sibling is None:
        return Row(label, "missing", size, "-", newer)
    upstream_bytes = getattr(sibling, "size", None)
    upstream = _size(upstream_bytes)
    if installed and upstream_bytes and installed != upstream_bytes:
        return Row(label, "changed", size, upstream, newer, upstream_bytes)
    expected = _lfs_digest(sibling)
    if verify and expected and installed and expected != content_digest(model.path):
        return Row(label, "changed", size, upstream, newer, upstream_bytes)
    return Row(label, "ok", size, upstream, newer, upstream_bytes)


def _print(rows: list[Row]) -> None:
    if rows:
        print(
            render_table(
                [[row.label, row.source, row.installed, row.upstream, row.newer or "-"] for row in rows],
                ("entry", "source", "installed", "upstream", "newer"),
            )
        )
    missing = [row for row in rows if row.source in {"missing", "unreachable"}]
    changed = [row for row in rows if row.source == "changed"]
    hints = [row for row in rows if row.newer]
    print(f"\n[INFO] checked={len(rows)} missing={len(missing)} changed={len(changed)} newer={len(hints)}")


def sourced_models(only: list[str] | None = None, models: Iterable[ModelDownload] | None = None) -> list[ModelDownload]:
    """Catalog entries with a download source, optionally narrowed to the named labels."""
    selected = [model for model in (MODELS if models is None else models) if model.url]
    if only:
        keep = set(only)
        selected = [model for model in selected if model.label in keep]
    return selected


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="check only these catalog labels")
    parser.add_argument("--verify", action="store_true", help="hash installed files and compare with the Hub")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)

    api = huggingface_hub.HfApi(token=project_cfg.HF_TOKEN)
    models = sourced_models(args.only)
    rows = [check(model, api, args.verify) for model in models]
    _print(rows)
    return 1 if any(row.source in {"missing", "unreachable"} for row in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
