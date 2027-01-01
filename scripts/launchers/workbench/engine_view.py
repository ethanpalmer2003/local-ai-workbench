"""LLM inference engine Workbench rows grouped by support specificity for this GPU."""

import re
from typing import TypedDict

from scripts.config.shared import inference_engines as engines

GPU_TITLE = "RX 7800 XT"
ENGINE_GROUPS: tuple[str, ...] = ("7800xt", "gfx110x", "rdna3", "amd_general", "generic", "other")
ENGINE_GROUP_TITLES: dict[str, str] = {
    "7800xt": "RX 7800 XT",
    "gfx110x": "gfx110x",
    "rdna3": "RDNA3",
    "amd_general": "AMD in general",
    "generic": "Generic",
    "other": "Other targets",
}
INSTALLED_STATUSES = frozenset({engines.EngineStatus.WORKING, engines.EngineStatus.BEHIND, engines.EngineStatus.PAUSED})
_CARD_7800XT = re.compile(r"\b7800\s*xt\b", re.IGNORECASE)
_GFX110X = re.compile(r"\bgfx110x\b", re.IGNORECASE)
_GFX110_RANGE = re.compile(r"\bgfx110([0-3])\s*-\s*gfx110([0-3])\b", re.IGNORECASE)
_GFX1101 = re.compile(r"\bgfx1101\b", re.IGNORECASE)
_GFX110_CODE = re.compile(r"\bgfx110[0-3]\b", re.IGNORECASE)
_GFX11_FAMILY = re.compile(r"\bgfx11(?:0[0-3])?\b", re.IGNORECASE)
_RDNA3 = re.compile(r"\brdna\s*3(?!\.\d)\b", re.IGNORECASE)


class EngineRow(TypedDict):
    id: str
    installed: bool
    status: str
    focus: str
    specificity: str
    moe_optimized: bool
    targets: list[str]
    os: list[str]
    builds: list[str]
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
        return "amd_general"
    return "other"


def _row(entry: engines.Engine) -> EngineRow:
    return {
        "id": entry.engine,
        "installed": entry.status in INSTALLED_STATUSES,
        "status": entry.status.value,
        "focus": entry.focus,
        "specificity": entry.specificity,
        "moe_optimized": entry.moe_optimized,
        "targets": list(entry.targets),
        "os": list(entry.os),
        "builds": list(entry.builds),
        "evidence": entry.evidence,
        "group": _group_for(entry),
    }


def payload() -> dict[str, object]:
    """Every YAML inference engine with its install state and backend-assigned GPU support group."""
    rank = {group: index for index, group in enumerate(ENGINE_GROUPS)}
    rows = [_row(entry) for entry in engines.engines()]
    rows.sort(key=lambda row: (rank[row["group"]], row["id"].casefold()))
    return {
        "gpu": GPU_TITLE,
        "groups": [{"id": group, "title": ENGINE_GROUP_TITLES[group]} for group in ENGINE_GROUPS],
        "engines": rows,
    }
