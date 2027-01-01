"""Inference engine Workbench rows: LLM GPU-support groups and the speech/media engines."""

import json
import re
from typing import TypedDict

from src.config import project_config as project_cfg
from src.config.shared import inference_engines as engines

GPU_TITLE = "RX 7800 XT"
ENGINE_GROUPS: tuple[str, ...] = ("7800xt", "gfx110x", "rdna3", "amd-general", "generic", "other")
ENGINE_GROUP_TITLES: dict[str, str] = {
    "7800xt": "RX 7800 XT",
    "gfx110x": "gfx110x",
    "rdna3": "RDNA3",
    "amd-general": "AMD in general",
    "generic": "Generic",
    "other": "Other targets",
}
ENGINE_INSTALL_SLUGS: dict[str, str] = {
    "Avalon": "avalon",
    "Caldera": "caldera",
    "KoboldCpp": "koboldcpp",
    "Lemonade Server": "lemonade_server",
    "llama.cpp": "llamacpp",
    "Loom": "loom",
    "PolyStrata": "polystrata",
    "RustingStrata": "rustingstrata",
    "Strata": "strata",
}
OTHER_GROUPS: tuple[tuple[str, str], ...] = (("asr", "ASR"), ("tts", "TTS"), ("image", "Image"), ("videogen", "Video"))
POPULARITY_CACHE = project_cfg.POPULARITY_CACHE
_CARD_7800XT = re.compile(r"\b7800\s*xt\b", re.IGNORECASE)
_GFX110X = re.compile(r"\bgfx110x\b", re.IGNORECASE)
_GFX110_RANGE = re.compile(r"\bgfx110([0-3])\s*-\s*gfx110([0-3])\b", re.IGNORECASE)
_GFX1101 = re.compile(r"\bgfx1101\b", re.IGNORECASE)
_GFX110_CODE = re.compile(r"\bgfx110[0-3]\b", re.IGNORECASE)
_GFX11_FAMILY = re.compile(r"\bgfx11(?:0[0-3])?\b", re.IGNORECASE)
_RDNA3 = re.compile(r"\brdna\s*3(?!\.\d)\b", re.IGNORECASE)


class EngineRow(TypedDict):
    id: str
    stars: int | None
    installed: bool
    status: str
    focus: str
    specificity: str
    moe_optimized: bool
    targets: list[str]
    os: list[str]
    builds: list[str]
    model_format: str
    model_sources: list[str]
    evidence: str
    group: str


def _matches_7800xt(targets: tuple[str, ...]) -> bool:
    return any(_CARD_7800XT.search(target) for target in targets)


def _matches_gfx110x(targets: tuple[str, ...]) -> bool:
    for target in targets:
        if _GFX110X.search(target) or _GFX1101.search(target):
            return True
        span = _GFX110_RANGE.search(target)
        if span and int(span.group(1)) <= 1 <= int(span.group(2)):
            return True
    return False


def _matches_rdna3(targets: tuple[str, ...]) -> bool:
    for target in targets:
        if _RDNA3.search(target) or _GFX110_CODE.search(target) or _GFX11_FAMILY.search(target):
            return True
    return False


def _group_for(entry: engines.Engine) -> str:
    if _matches_7800xt(entry.targets):
        return "7800xt"
    if _matches_gfx110x(entry.targets):
        return "gfx110x"
    if _matches_rdna3(entry.targets):
        return "rdna3"
    if entry.focus == "generic" and "amd" in entry.gpu:
        return "generic"
    if entry.focus == "amd" and entry.specificity in {"generic", "vendor"}:
        return "amd-general"
    return "other"


def _add_stars(rows: object, stars: dict[str, int]) -> None:
    if not isinstance(rows, list):
        return
    for row in rows:
        if not isinstance(row, dict):
            continue
        repo = row.get("repo")
        if repo and "stars" in row and "error" not in row:
            stars.setdefault(str(repo), int(row["stars"]))


def _repo_stars() -> dict[str, int]:
    """Repo-keyed stars from the unified popularity cache, accepting the older split sections."""
    try:
        data = json.loads(POPULARITY_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    stars: dict[str, int] = {}
    _add_stars(data.get("repos"), stars)
    for section in ("frameworks", "engines"):
        _add_stars(data.get(section), stars)
    return stars


def _installed(entry: engines.Engine) -> bool:
    """Whether the engine's framework folder exists on this host."""
    slug = ENGINE_INSTALL_SLUGS.get(entry.engine)
    return slug is not None and project_cfg.framework_install_dir(f"llm/{slug}").is_dir()


def _row(entry: engines.Engine, stars: dict[str, int]) -> EngineRow:
    return {
        "id": entry.engine,
        "stars": stars.get(entry.repo) if entry.repo else None,
        "installed": _installed(entry),
        "status": entry.status.value,
        "focus": entry.focus,
        "specificity": entry.specificity,
        "moe_optimized": entry.moe_optimized,
        "targets": list(entry.targets),
        "os": list(entry.os),
        "builds": list(entry.builds),
        "model_format": entry.model_format or "",
        "model_sources": list(entry.model_sources),
        "evidence": entry.evidence,
        "group": _group_for(entry),
    }


def payload() -> dict[str, object]:
    """Every YAML inference engine with its install state and backend-assigned GPU support group."""
    rank = {group: index for index, group in enumerate(ENGINE_GROUPS)}
    rows = [_row(entry, _repo_stars()) for entry in engines.engines(family="llm")]
    rows.sort(key=lambda row: (rank[row["group"]], row["id"].casefold()))
    return {
        "gpu": GPU_TITLE,
        "groups": [{"id": group, "title": ENGINE_GROUP_TITLES[group]} for group in ENGINE_GROUPS],
        "engines": rows,
    }


class OtherEngineRow(TypedDict):
    id: str
    group: str
    family: str
    purposes: list[str]
    status: str
    repo: str
    stars: int | None
    builds: list[str]
    model_format: str
    model_sources: list[str]
    evidence: str


def _other_row(entry: engines.Engine, group: str, stars: dict[str, int]) -> OtherEngineRow:
    return {
        "id": entry.engine,
        "group": group,
        "family": entry.family,
        "purposes": list(entry.purposes),
        "status": entry.status.value,
        "repo": entry.repo or "",
        "stars": stars.get(entry.repo) if entry.repo else None,
        "builds": list(entry.builds),
        "model_format": entry.model_format or "",
        "model_sources": list(entry.model_sources),
        "evidence": entry.evidence,
    }


def other_payload() -> dict[str, object]:
    """Speech and media engines from the unified roster, grouped by their purpose."""
    stars = _repo_stars()
    rank = {group: index for index, (group, _title) in enumerate(OTHER_GROUPS)}
    rows = [
        _other_row(entry, group, stars)
        for group, _title in OTHER_GROUPS
        for entry in engines.engines()
        if group in entry.purposes
    ]
    rows.sort(key=lambda row: (rank[row["group"]], row["id"].casefold()))
    return {"groups": [{"id": group, "title": title} for group, title in OTHER_GROUPS], "engines": rows}
