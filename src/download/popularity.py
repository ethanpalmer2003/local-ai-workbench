"""Popularity ranks for everything this repo downloads from third parties.

One refresh fetches the public metric each owner already exposes (Hub downloads and likes, GitHub stars, registry
monthly downloads). It writes one repo-keyed star inventory and the other metric sections to the shared-state cache
beside the model metadata inventory, and prints ranked tables. Raw metrics only: nothing here assigns a cooldown tier,
and private Hub repos stay in their
own section. Entries with no public source to measure are listed as unrankable instead of being guessed at.
"""

import argparse
import json
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import huggingface_hub
import requests
from packaging.requirements import InvalidRequirement, Requirement

from src.config import project_config as project_cfg
from src.config.models.catalog import MODELS
from src.config.models.types import ModelDownload
from src.config.shared import inference_engines
from src.download.frameworks import framework_catalog as cfg
from src.download.frameworks import github
from src.download.frameworks.update_types import ReleaseType
from src.download.models.http_transfer import civitai_headers
from src.download.models.hub_sources import parse_url
from src.shared.tables import render_table

CACHE_PATH = project_cfg.POPULARITY_CACHE


@dataclass(frozen=True)
class RepoMembership:
    """Framework tools and engines grouped by their public repo, plus unrankable names."""

    tools: dict[str, list[str]]
    engines: dict[str, list[str]]
    unrankable: list[dict[str, str]]


@dataclass(frozen=True)
class FetchSources:
    """Injectable network sources and dependency list for refresh and fill."""

    github_get: Callable[..., Any] | None = None
    hf_info: Callable[[str], object] | None = None
    http_get: Callable[..., Any] | None = None
    civitai_get: Callable[..., Any] | None = None
    direct_dependencies: list[str] | None = None


@dataclass(frozen=True)
class ResolvedFetch:
    """Fetch sources with defaults applied."""

    github_get: Callable[..., Any]
    model_info: Callable[[str], object]
    http_get: Callable[..., Any]
    civitai_get: Callable[..., Any]
    direct_dependencies: list[str] | None


def _resolve_sources(sources: FetchSources | None) -> ResolvedFetch:
    """Apply the default network helpers to one injectable source bundle."""
    active = FetchSources() if sources is None else sources
    return ResolvedFetch(
        github_get=github.get_json if active.github_get is None else active.github_get,
        model_info=_default_model_info if active.hf_info is None else active.hf_info,
        http_get=requests.get if active.http_get is None else active.http_get,
        civitai_get=requests.get if active.civitai_get is None else active.civitai_get,
        direct_dependencies=active.direct_dependencies,
    )


def _direct_dependencies(pyproject: Path) -> list[str]:
    """Package names this repo's own environment installs directly, from pyproject."""
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    names = []
    for line in data.get("project", {}).get("dependencies", []):
        try:
            names.append(Requirement(str(line)).name)
        except InvalidRequirement:
            continue
    return names


def _repo_row(repo: str, tools: list[str], engines: list[str], get_json: Callable[..., Any]) -> dict[str, Any]:
    """Stars and recency for one repository, keeping its catalog membership."""
    try:
        payload = get_json(f"{github.API}/repos/{repo}")
        return {
            "repo": repo,
            "stars": int(payload.get("stargazers_count") or 0),
            "forks": int(payload.get("forks_count") or 0),
            "updated": str(payload.get("pushed_at") or "") or None,
            "tools": tools,
            "engines": engines,
        }
    except Exception as error:
        return {"repo": repo, "error": str(error), "tools": tools, "engines": engines}


def _repo_rows(membership: RepoMembership, get_json: Callable[..., Any]) -> list[dict[str, Any]]:
    """Stars and recency per distinct repository, with every framework tool and engine that names it."""
    return [
        _repo_row(repo, sorted(membership.tools.get(repo, [])), sorted(membership.engines.get(repo, [])), get_json)
        for repo in sorted(set(membership.tools) | set(membership.engines))
    ]


def _repo_membership() -> RepoMembership:
    """All repo references from framework catalog and engine records, plus rows with no public repo."""
    tools: dict[str, list[str]] = {}
    engines: dict[str, list[str]] = {}
    unrankable: list[dict[str, str]] = []
    for tool in cfg.TOOLS:
        if tool.repo:
            tools.setdefault(tool.repo, []).append(tool.name)
        elif tool.package and tool.release_type in (ReleaseType.NPM, ReleaseType.PYPI):
            continue
        else:
            unrankable.append({"kind": "framework", "name": tool.name, "reason": "no repo or package"})
    for entry in inference_engines.engines():
        if entry.repo:
            engines.setdefault(entry.repo, []).append(entry.engine)
        else:
            unrankable.append({"kind": "engine", "name": entry.engine, "reason": "no GitHub repo"})
    return RepoMembership(tools=tools, engines=engines, unrankable=unrankable)


def _model_membership() -> tuple[dict[str, list[str]], list[dict[str, str]]]:
    """Hub repositories in the catalog, grouped with their labels and unrankable model rows."""
    grouped: dict[str, list[str]] = {}
    unrankable = []
    for model in MODELS:
        if not model.url:
            unrankable.append({"kind": "model", "name": model.label, "reason": "no source url"})
        elif "civitai.com" in model.url or "civitai.com/models/" in (model.source_page or ""):
            continue
        elif not model.url.startswith("https://huggingface.co/"):
            unrankable.append({"kind": "model", "name": model.label, "reason": "non-Hub url"})
        else:
            grouped.setdefault(parse_url(model.url).repo_id, []).append(model.label)
    return grouped, unrankable


def _model_repo_row(repo: str, labels: list[str], info_for: Callable[[str], object]) -> dict[str, Any]:
    """Downloads, likes and visibility for one Hub repository."""
    try:
        info = info_for(repo)
        modified = getattr(info, "lastModified", None) or getattr(info, "last_modified", None)
        recent = int(getattr(info, "downloads", 0) or 0)
        all_time = getattr(info, "downloads_all_time", None)
        if all_time is None:
            all_time = getattr(info, "downloadsAllTime", None)
        return {
            "repo": repo,
            "downloads": int(all_time) if all_time is not None else recent,
            "downloads_recent": recent,
            "likes": int(getattr(info, "likes", 0) or 0),
            "private": bool(getattr(info, "private", False)),
            "gated": bool(getattr(info, "gated", False)),
            "updated": str(modified) if modified else None,
            "labels": labels,
        }
    except Exception as error:
        return {"repo": repo, "error": str(error), "labels": labels}


def _model_rows(info_for: Callable[[str], object]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Downloads, likes and visibility per distinct Hub repo in the catalog."""
    grouped, unrankable = _model_membership()
    rows = [_model_repo_row(repo, sorted(grouped[repo]), info_for) for repo in sorted(grouped)]
    return rows, unrankable


CIVITAI_VERSION = re.compile(r"civitai\.com/api/download/models/(\d+)")
CIVITAI_MODEL_PAGE = re.compile(r"civitai\.com/models/(\d+)")


def _civitai_entries(models: list[ModelDownload] | None = None) -> list[tuple[str, int, list[str]]]:
    """Civitai version and model-page entries the catalog cites, with their labels."""
    records = list(MODELS if models is None else models)
    grouped: dict[int, list[str]] = {}
    for model in records:
        matched = CIVITAI_VERSION.search(model.url or "")
        if matched:
            grouped.setdefault(int(matched.group(1)), []).append(model.label)
    entries = [("version", version_id, sorted(grouped[version_id])) for version_id in sorted(grouped)]
    covered = {label for _kind, _ident, labels in entries for label in labels}
    by_model: dict[int, list[str]] = {}
    for model in records:
        matched = CIVITAI_MODEL_PAGE.search(model.source_page or "")
        if matched and model.label not in covered:
            by_model.setdefault(int(matched.group(1)), []).append(model.label)
    entries.extend(("model", model_id, sorted(by_model[model_id])) for model_id in sorted(by_model))
    return entries


def _civitai_entry_row(
    entry: tuple[str, int, list[str]], get: Callable[..., Any], headers: dict[str, str]
) -> dict[str, Any]:
    """Fetch one Civitai version or model-page row."""
    kind, ident, labels = entry
    if kind == "version":
        return _civitai_version_row(get, ident, labels, headers)
    return _civitai_model_row(get, ident, labels, headers)


def _civitai_rows(get: Callable[..., Any], models: list[ModelDownload] | None = None) -> list[dict[str, Any]]:
    """Download counts per Civitai version the catalog pins, using the env token when one is set."""
    headers = civitai_headers()
    return [_civitai_entry_row(entry, get, headers) for entry in _civitai_entries(models)]


def _civitai_stats(body: dict[str, Any]) -> dict[str, Any]:
    """The stats object of one Civitai response, empty when the shape differs."""
    raw_stats = body.get("stats")
    return raw_stats if isinstance(raw_stats, dict) else {}


def _civitai_counts(stats: dict[str, Any]) -> tuple[int, int]:
    """Download and rating counts from one Civitai stats object, whichever spelling the endpoint used."""
    return int(stats.get("downloadCount") or 0), int(stats.get("ratingCount") or stats.get("thumbsUpCount") or 0)


def _civitai_body(get: Callable[..., Any], url: str, headers: dict[str, str]) -> dict[str, Any]:
    """One Civitai JSON object, or a loud error when the shape differs."""
    payload = get(url, headers=headers, timeout=30)
    payload.raise_for_status()
    body = payload.json()
    if not isinstance(body, dict):
        raise ValueError("Civitai returned a non-object response")
    return body


def _civitai_version_row(
    get: Callable[..., Any], version_id: int, labels: list[str], headers: dict[str, str]
) -> dict[str, Any]:
    """Stats for one pinned Civitai version, with its model's access state when the API answers."""
    try:
        body = _civitai_body(get, f"https://civitai.com/api/v1/model-versions/{version_id}", headers)
        stats = _civitai_stats(body)
        access = None
        model_id = body.get("modelId")
        if model_id:
            try:
                model_body = _civitai_body(get, f"https://civitai.com/api/v1/models/{model_id}", headers)
                access = str(model_body.get("availability") or "") or None
            except Exception:
                access = None
        downloads, ratings = _civitai_counts(stats)
        return {
            "version_id": version_id,
            "model_id": model_id,
            "name": str(body.get("name") or version_id),
            "downloads": downloads,
            "ratings": ratings,
            "access": access,
            "updated": str(body.get("updatedAt") or "") or None,
            "labels": labels,
        }
    except Exception as error:
        return {"version_id": version_id, "error": str(error), "labels": labels}


def _civitai_model_row(
    get: Callable[..., Any], model_id: int, labels: list[str], headers: dict[str, str]
) -> dict[str, Any]:
    """Stats for one Civitai model page the catalog cites as provenance without a download URL."""
    try:
        body = _civitai_body(get, f"https://civitai.com/api/v1/models/{model_id}", headers)
        stats = _civitai_stats(body)
        raw_versions = body.get("modelVersions")
        versions = [item for item in raw_versions if isinstance(item, dict)] if isinstance(raw_versions, list) else []
        dated = [
            (
                str(item.get("updatedAt") or item.get("publishedAt") or item.get("createdAt") or ""),
                int(item["id"]) if item.get("id") else 0,
            )
            for item in versions
        ]
        dated = [(stamp, version_id) for stamp, version_id in dated if stamp]
        latest = max(dated) if dated else None
        latest_version = latest[1] if latest and latest[1] else None
        if latest_version is None:
            latest_version = next((int(item["id"]) for item in versions if item.get("id")), None)
        updated = latest[0] if latest else str(body.get("updatedAt") or "") or None
        downloads, ratings = _civitai_counts(stats)
        return {
            "version_id": latest_version,
            "model_id": model_id,
            "name": str(body.get("name") or model_id),
            "downloads": downloads,
            "ratings": ratings,
            "access": str(body.get("availability") or "") or None,
            "updated": updated,
            "labels": labels,
        }
    except Exception as error:
        return {"version_id": None, "model_id": model_id, "error": str(error), "labels": labels}


def _package_entries(direct: list[str] | None = None) -> list[tuple[str, str]]:
    """Registry package rows: catalog packages without a repo, plus direct dependencies."""
    wanted: dict[tuple[str, str], None] = {}
    for tool in cfg.TOOLS:
        if tool.package and not tool.repo:
            source = "pypi" if tool.release_type == ReleaseType.PYPI else "npm"
            wanted[(source, tool.package)] = None
    for name in direct if direct is not None else _direct_dependencies(project_cfg.BASE_DIR / "pyproject.toml"):
        wanted.setdefault(("pypi", name), None)
    return sorted(wanted)


def _package_row(source: str, name: str, get: Callable[..., Any]) -> dict[str, Any]:
    """Monthly downloads and freshness for one package row."""
    try:
        monthly, updated = _package_metric(source, name, get)
        return {"name": name, "source": source, "monthly_downloads": monthly, "updated": updated}
    except Exception as error:
        return {"name": name, "source": source, "error": str(error)}


def _package_rows(get: Callable[..., Any], direct: list[str] | None = None) -> list[dict[str, Any]]:
    """Monthly downloads for catalog packages without a repo, plus this repo's direct dependencies."""
    return [_package_row(source, name, get) for source, name in _package_entries(direct)]


def _package_metric(source: str, name: str, get: Callable[..., Any]) -> tuple[int, str | None]:
    """Monthly downloads and latest release stamp for one registry package."""
    quoted = quote(name, safe="")
    if source == "npm":
        payload = get(f"https://api.npmjs.org/downloads/point/last-month/{quoted}", timeout=30)
        payload.raise_for_status()
        body = payload.json()
        monthly = int(body.get("downloads") or 0) if isinstance(body, dict) else 0
        registry = get(f"https://registry.npmjs.org/{quoted}", timeout=30)
        registry.raise_for_status()
        document = registry.json()
        times = document.get("time") if isinstance(document, dict) else None
        modified = times.get("modified") if isinstance(times, dict) else None
        return monthly, str(modified) if modified else None
    payload = get(f"https://pypistats.org/api/packages/{quoted}/recent", timeout=30)
    payload.raise_for_status()
    body = payload.json()
    inner = body.get("data") if isinstance(body, dict) else None
    monthly = int(inner.get("last_month") or 0) if isinstance(inner, dict) else 0
    document_response = get(f"https://pypi.org/pypi/{quoted}/json", timeout=30)
    document_response.raise_for_status()
    document = document_response.json()
    if not isinstance(document, dict):
        return monthly, None
    info = document.get("info")
    version = str(info.get("version") or "") if isinstance(info, dict) else ""
    files = document.get("releases", {}).get(version) or []
    stamps = [str(item.get("upload_time")) for item in files if isinstance(item, dict) and item.get("upload_time")]
    return monthly, max(stamps) if stamps else None


def _refresh(*, sources: FetchSources | None = None, cache_path: Path | None = None) -> dict[str, Any]:
    """Fetch every metric, write the cache beside the model metadata inventory, and return it."""
    fetch = _resolve_sources(sources)
    membership = _repo_membership()
    repo_rows = _repo_rows(membership, fetch.github_get)
    models, unrankable_models = _model_rows(fetch.model_info)
    payload: dict[str, Any] = {
        "updated_at": datetime.now(UTC).isoformat(),
        "repos": repo_rows,
        "models": models,
        "civitai": _civitai_rows(fetch.civitai_get),
        "packages": _package_rows(fetch.http_get, fetch.direct_dependencies),
        "unrankable": membership.unrankable + unrankable_models,
    }
    target = CACHE_PATH if cache_path is None else cache_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def _load(path: Path | None = None) -> dict[str, Any] | None:
    """The cached inventory, or None when no refresh has run yet."""
    target = CACHE_PATH if path is None else path
    if not target.is_file():
        return None
    data = json.loads(target.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


REPO_METRICS = ("stars", "forks", "updated")
MODEL_METRICS = ("downloads", "downloads_recent", "likes", "updated")
CIVITAI_METRICS = ("name", "downloads", "ratings", "updated")
PACKAGE_METRICS = ("monthly_downloads", "updated")
SECTION_METRICS = {
    "repos": REPO_METRICS,
    "models": MODEL_METRICS,
    "civitai": CIVITAI_METRICS,
    "packages": PACKAGE_METRICS,
}


def _row_empty(row: object, fields: tuple[str, ...]) -> bool:
    """Whether one inventory row still lacks a metric or carries an error."""
    if not isinstance(row, dict) or "error" in row:
        return True
    return any(row.get(field) is None or row.get(field) == "" for field in fields)


def empty_counts(payload: dict[str, Any]) -> dict[str, int]:
    """Count rows with missing metrics in each fillable section."""
    return {
        section: sum(1 for row in payload.get(section, []) if _row_empty(row, fields))
        for section, fields in SECTION_METRICS.items()
    }


def _default_model_info(repo: str) -> object:
    """Hub metadata for one model repository."""
    return huggingface_hub.HfApi(token=project_cfg.HF_TOKEN).model_info(
        repo, expand=["downloads", "downloadsAllTime", "likes", "private", "gated", "lastModified"]
    )


def _fill_repos(
    rows: list[dict[str, Any]] | None, membership: RepoMembership, get_json: Callable[..., Any]
) -> list[dict[str, Any]]:
    existing = {str(row["repo"]): row for row in rows or [] if isinstance(row, dict) and row.get("repo")}
    result = []
    for repo in sorted(set(membership.tools) | set(membership.engines)):
        tools = sorted(membership.tools.get(repo, []))
        engines = sorted(membership.engines.get(repo, []))
        current = existing.pop(repo, None)
        if current is None or _row_empty(current, REPO_METRICS):
            result.append(_repo_row(repo, tools, engines, get_json))
        else:
            result.append({**current, "tools": tools, "engines": engines})
    result.extend(existing.values())
    return result


def _fill_models(rows: list[dict[str, Any]] | None, info_for: Callable[[str], object]) -> list[dict[str, Any]]:
    grouped, _unrankable = _model_membership()
    existing = {str(row["repo"]): row for row in rows or [] if isinstance(row, dict) and row.get("repo")}
    result = []
    for repo in sorted(grouped):
        labels = sorted(grouped[repo])
        current = existing.pop(repo, None)
        if current is None or _row_empty(current, MODEL_METRICS):
            result.append(_model_repo_row(repo, labels, info_for))
        else:
            result.append({**current, "labels": labels})
    result.extend(existing.values())
    return result


def _fill_civitai(
    rows: list[dict[str, Any]] | None,
    entries: list[tuple[str, int, list[str]]],
    get: Callable[..., Any],
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    existing = {
        tuple(sorted(str(label) for label in row.get("labels", []))): row for row in rows or [] if isinstance(row, dict)
    }
    result = []
    for entry in entries:
        key = tuple(sorted(entry[2]))
        current = existing.pop(key, None)
        if current is None or _row_empty(current, CIVITAI_METRICS):
            result.append(_civitai_entry_row(entry, get, headers))
        else:
            result.append({**current, "labels": entry[2]})
    result.extend(existing.values())
    return result


def _fill_packages(
    rows: list[dict[str, Any]] | None, get: Callable[..., Any], direct: list[str] | None
) -> list[dict[str, Any]]:
    existing = {
        (str(row.get("source")), str(row.get("name"))): row
        for row in rows or []
        if isinstance(row, dict) and row.get("name")
    }
    result = []
    for source, name in _package_entries(direct):
        current = existing.pop((source, name), None)
        if current is None or _row_empty(current, PACKAGE_METRICS):
            result.append(_package_row(source, name, get))
        else:
            result.append(current)
    result.extend(existing.values())
    return result


def _fill(*, sources: FetchSources | None = None, cache_path: Path | None = None) -> dict[str, Any]:
    """Retry only missing or errored rows and write the cache when anything changed."""
    target = CACHE_PATH if cache_path is None else cache_path
    payload = _load(target)
    if payload is None:
        return _refresh(sources=sources, cache_path=cache_path)
    fetch = _resolve_sources(sources)
    membership = _repo_membership()
    _grouped, unrankable_models = _model_membership()
    updated = dict(payload)
    updated["repos"] = _fill_repos(payload.get("repos"), membership, fetch.github_get)
    updated["models"] = _fill_models(payload.get("models"), fetch.model_info)
    updated["civitai"] = _fill_civitai(payload.get("civitai"), _civitai_entries(), fetch.civitai_get, civitai_headers())
    updated["packages"] = _fill_packages(payload.get("packages"), fetch.http_get, fetch.direct_dependencies)
    updated["unrankable"] = membership.unrankable + unrankable_models
    changed = any(updated.get(section) != payload.get(section) for section in (*SECTION_METRICS, "unrankable"))
    if changed:
        updated["updated_at"] = datetime.now(UTC).isoformat()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
    return updated


def _bands(count: int) -> list[str]:
    """Mainstream/mid/niche labels by position in a descending ranking. small sets stay unbanded."""
    if count < 4:
        return ["mid"] * count
    edge = count // 4
    return ["mainstream" if i < edge else "niche" if i >= count - edge else "mid" for i in range(count)]


def _ranked(rows: list[dict[str, Any]], key: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Rows carrying the metric sorted descending, then the error rows in repo order."""
    good = sorted(
        (row for row in rows if "error" not in row), key=lambda row: (-int(row.get(key) or 0), _row_name(row))
    )
    bad = sorted((row for row in rows if "error" in row), key=_row_name)
    return good, bad


def _row_name(row: dict[str, Any]) -> str:
    """The display name of one inventory row, across every section's keying."""
    return str(row.get("repo") or row.get("name") or row.get("version_id") or "")


def _print_errors(rows: list[dict[str, Any]], label: str) -> None:
    for row in rows:
        print(f"[WARN] {label} {_row_name(row)}: {row.get('error')}")


def _band_map(rows: list[dict[str, Any]]) -> dict[int, str]:
    """Band per row identity, assigned by metric rank before any display reordering."""
    bands = _bands(len(rows))
    return {id(row): bands[i] for i, row in enumerate(rows)}


def _display_order(rows: list[dict[str, Any]], oldest_first: bool) -> list[dict[str, Any]]:
    """Metric order normally. stalest last-updated first when asked. Bands travel with their rows."""
    if not oldest_first:
        return rows
    return sorted(rows, key=lambda row: (str(row.get("updated") or "9999"), str(row.get("repo") or row.get("name"))))


def _updated(row: dict[str, Any]) -> str:
    return str(row.get("updated") or "-")[:10]


def _print_rankings(payload: dict[str, Any], *, oldest_first: bool = False) -> None:
    """Ranked tables per class from one cached inventory. private models stay in their own section."""
    print(f"[INFO] Popularity inventory updated {payload.get('updated_at', 'unknown')}")
    repos = payload.get("repos", [])
    frameworks, bad = _ranked([row for row in repos if row.get("tools")], "stars")
    band_of = _band_map(frameworks)
    print(
        render_table(
            [
                [i + 1, row["repo"], row["stars"], _updated(row), band_of[id(row)]]
                for i, row in enumerate(_display_order(frameworks, oldest_first))
            ],
            ("rank", "framework repo", "stars", "updated", "band"),
        )
    )
    _print_errors(bad, "framework")
    engines, bad = _ranked([row for row in repos if row.get("engines")], "stars")
    band_of = _band_map(engines)
    if engines:
        print(
            render_table(
                [
                    [
                        i + 1,
                        row["repo"],
                        ", ".join(row.get("engines", [])),
                        row["stars"],
                        _updated(row),
                        band_of[id(row)],
                    ]
                    for i, row in enumerate(_display_order(engines, oldest_first))
                ],
                ("rank", "engine repo", "engines", "stars", "updated", "band"),
            )
        )
    _print_errors(bad, "engine")
    models = payload.get("models", [])
    public = [row for row in models if not row.get("private") and "error" not in row]
    private = [row for row in models if row.get("private")]
    public, bad = _ranked(public, "downloads")
    band_of = _band_map(public)
    print(
        render_table(
            [
                [
                    i + 1,
                    row["repo"],
                    row["downloads"],
                    row.get("downloads_recent", "-"),
                    row["likes"],
                    _updated(row),
                    band_of[id(row)],
                ]
                for i, row in enumerate(_display_order(public, oldest_first))
            ],
            ("rank", "model repo", "downloads all-time", "downloads 30d", "likes", "updated", "band"),
        )
    )
    if private:
        print("[INFO] Private or gated model repos (not banded):")
        print(
            render_table(
                [
                    [
                        row["repo"],
                        row.get("downloads", "-"),
                        row.get("likes", "-"),
                        _updated(row),
                        "gated" if row.get("gated") else "private",
                    ]
                    for row in _display_order(private, oldest_first)
                ],
                ("model repo", "downloads", "likes", "updated", "access"),
            )
        )
    _print_errors([row for row in models if "error" in row], "model")
    civitai, bad = _ranked(payload.get("civitai", []), "downloads")
    band_of = _band_map(civitai)
    if civitai:
        print(
            render_table(
                [
                    [
                        i + 1,
                        row["name"],
                        row["downloads"],
                        row["ratings"],
                        row.get("access") or "-",
                        _updated(row),
                        band_of[id(row)],
                    ]
                    for i, row in enumerate(_display_order(civitai, oldest_first))
                ],
                ("rank", "civitai version", "downloads", "ratings", "access", "updated", "band"),
            )
        )
    _print_errors(bad, "civitai version")
    packages, bad = _ranked(payload.get("packages", []), "monthly_downloads")
    band_of = _band_map(packages)
    print(
        render_table(
            [
                [i + 1, row["name"], row["source"], row["monthly_downloads"], _updated(row), band_of[id(row)]]
                for i, row in enumerate(_display_order(packages, oldest_first))
            ],
            ("rank", "package", "source", "monthly downloads", "updated", "band"),
        )
    )
    _print_errors(bad, "package")
    for entry in payload.get("unrankable", []):
        print(f"[UNRANKABLE] {entry.get('kind')} {entry.get('name')}: {entry.get('reason')}")


def main(argv: list[str] | None = None) -> int:
    """Print the cached rankings, refreshing or filling first when asked."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="refetch every metric and rewrite the cache")
    parser.add_argument("--fill", action="store_true", help="refetch only missing or errored rows")
    parser.add_argument("--oldest", action="store_true", help="list stalest last-updated first instead of by rank")
    args = parser.parse_args(argv)
    if args.refresh and args.fill:
        parser.error("use either --refresh or --fill")
    if args.refresh:
        payload = _refresh()
    elif args.fill:
        before = _load()
        if before is not None:
            counts = empty_counts(before)
            print("[INFO] Empty entries before fill: " + ", ".join(f"{key} {value}" for key, value in counts.items()))
        payload = _fill()
        counts = empty_counts(payload)
        print("[INFO] Empty entries after fill: " + ", ".join(f"{key} {value}" for key, value in counts.items()))
    else:
        payload = _load()
    if payload is None:
        payload = _refresh()
    _print_rankings(payload, oldest_first=args.oldest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
