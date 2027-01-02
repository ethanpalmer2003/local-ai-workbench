"""Which inference engines this host has, where each stands, and what support it targets.

One record per engine project, so membership, status and support classification are read here
instead of restated on benchmarks. `working` is active. Every other status marks the engine's
catalog rows inactive and supplies their deferred reason. Behind, paused, blocked or broken must
say what would change it. `focus` separates generic multi-vendor engines from AMD- or NVIDIA-focused
ones. `specificity` is the ordered support breadth: generic, vendor, architecture, card. `targets`
records README architecture, family or card names, and `moe_optimized` marks explicit MoE or expert
optimization.
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

RECORDS_PATH = Path(__file__).with_name("inference_engines.yaml")
REQUIRED = ("engine", "status", "evidence", "builds")
OPERATING_SYSTEMS = ("windows", "linux", "macos")
GPU_VENDORS = ("amd", "nvidia", "intel", "apple", "cpu")
BUILD_KINDS = ("vulkan", "rocm", "cuda", "hrx")
FOCUSES = ("generic", "amd", "nvidia")
SPECIFICITIES = ("generic", "vendor", "architecture", "card")
EXPLAINED = frozenset({"behind", "paused", "blocked", "broken"})


class EngineStatus(str, Enum):
    """Where an engine stands: serving, behind, paused, blocked, broken or untested."""

    WORKING = "working"
    BEHIND = "behind"
    PAUSED = "paused"
    BLOCKED = "blocked"
    BROKEN = "broken"
    UNTESTED = "untested"


@dataclass(frozen=True)
class EngineVariant:
    """A sparse status override for one narrower OS, build or GPU scope."""

    status: EngineStatus
    evidence: str
    os: str | None = None
    build: str | None = None
    gpu: str | None = None
    cause: str | None = None
    revisit: str | None = None


@dataclass(frozen=True)
class Engine:
    """One inference engine project, its status here, and the evidence for that status."""

    engine: str
    status: EngineStatus
    evidence: str
    focus: str
    specificity: str
    moe_optimized: bool
    family: str = "llm"
    purposes: tuple[str, ...] = ()
    backends: str | None = None
    as_of: str | None = None
    note: str | None = None
    cause: str | None = None
    revisit: str | None = None
    source: str | None = None
    repo: str | None = None
    links: tuple[str, ...] = ()
    model_format: str | None = None
    model_sources: tuple[str, ...] = ()
    os: tuple[str, ...] = ()
    gpu: tuple[str, ...] = ()
    builds: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()
    variants: tuple[EngineVariant, ...] = ()


def _variant(
    raw: object,
    engine: str,
    index: int,
    *,
    parent_status: EngineStatus,
    parent_os: tuple[str, ...],
    parent_gpu: tuple[str, ...],
    parent_builds: tuple[str, ...],
) -> EngineVariant:
    if not isinstance(raw, dict):
        raise ValueError(f"Engine {engine} variant {index} must be a mapping")
    selectors = {field: str(raw[field]) for field in ("os", "build", "gpu") if raw.get(field) is not None}
    if not selectors:
        raise ValueError(f"Engine {engine} variant {index} needs os, build or gpu")
    allowed = {"os": parent_os, "build": parent_builds, "gpu": parent_gpu}
    for field, value in selectors.items():
        if value not in allowed[field]:
            raise ValueError(f"Engine {engine} variant {index} {field} must be one of: {', '.join(allowed[field])}")
    status_name = str(raw.get("status") or "")
    if status_name not in {item.value for item in EngineStatus}:
        raise ValueError(f"Engine {engine} variant {index} has an undeclared status: {status_name}")
    status = EngineStatus(status_name)
    if status is parent_status:
        raise ValueError(f"Engine {engine} variant {index} repeats the parent status")
    evidence = str(raw.get("evidence") or "")
    if not evidence:
        raise ValueError(f"Engine {engine} variant {index} needs evidence")
    cause = str(raw["cause"]) if raw.get("cause") else None
    revisit = str(raw["revisit"]) if raw.get("revisit") else None
    if status.value in EXPLAINED and not (cause and revisit):
        raise ValueError(f"Engine {engine} variant {index} is {status.value}, so it needs both cause and revisit")
    return EngineVariant(
        status=status,
        evidence=evidence,
        os=selectors.get("os"),
        build=selectors.get("build"),
        gpu=selectors.get("gpu"),
        cause=cause,
        revisit=revisit,
    )


def _variants(
    raw: dict[str, object], name: str, status: str, support: dict[str, tuple[str, ...]]
) -> tuple[EngineVariant, ...]:
    variants_raw = raw.get("variants") or []
    if not isinstance(variants_raw, list):
        raise ValueError(f"Engine {name} variants must be a list")
    variants = tuple(
        _variant(
            item,
            name,
            position,
            parent_status=EngineStatus(status),
            parent_os=support["os"],
            parent_gpu=support["gpu"],
            parent_builds=support["builds"],
        )
        for position, item in enumerate(variants_raw, 1)
    )
    for left_index, left in enumerate(variants):
        for right in variants[left_index + 1 :]:
            compatible = all(
                getattr(left, field) is None
                or getattr(right, field) is None
                or getattr(left, field) == getattr(right, field)
                for field in ("os", "build", "gpu")
            )
            left_specificity = sum(getattr(left, field) is not None for field in ("os", "build", "gpu"))
            right_specificity = sum(getattr(right, field) is not None for field in ("os", "build", "gpu"))
            if compatible and left_specificity == right_specificity:
                raise ValueError(f"Engine {name} variants overlap at the same specificity")
    return variants


def _url_list(raw: dict[str, object], field: str, name: str) -> tuple[str, ...]:
    listed = raw.get(field) or []
    if not isinstance(listed, list) or any(
        not isinstance(item, str) or not item.startswith(("http://", "https://")) for item in listed
    ):
        raise ValueError(f"Engine {name} {field} must be a list of http(s) URLs")
    return tuple(listed)


def _engine_links(raw: dict[str, object], name: str) -> tuple[str, ...]:
    return _url_list(raw, "links", name)


def _model_format(raw: dict[str, object], name: str) -> str | None:
    value = raw.get("model_format")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Engine {name} model_format must be a non-empty string")
    return value.strip()


def _targets(raw: dict[str, object], name: str, specificity: str) -> tuple[str, ...]:
    listed = raw.get("targets")
    if not isinstance(listed, list) or any(not isinstance(item, str) or not item.strip() for item in listed):
        raise ValueError(f"Engine {name} targets must be a list of non-empty strings")
    targets = tuple(item.strip() for item in listed)
    if len(set(targets)) != len(targets):
        raise ValueError(f"Engine {name} targets must not repeat")
    if specificity == "generic" and targets:
        raise ValueError(f"Engine {name} generic support cannot name targets")
    if specificity in ("architecture", "card") and not targets:
        raise ValueError(f"Engine {name} specificity {specificity} needs targets")
    return targets


def _classification(
    raw: dict[str, object], name: str, support: dict[str, tuple[str, ...]]
) -> tuple[str, str, tuple[str, ...], bool]:
    focus = str(raw.get("focus") or "")
    if focus not in FOCUSES:
        raise ValueError(f"Engine {name} focus must be one of: {', '.join(FOCUSES)}")
    specificity = str(raw.get("specificity") or "")
    if specificity not in SPECIFICITIES:
        raise ValueError(f"Engine {name} specificity must be one of: {', '.join(SPECIFICITIES)}")
    if (focus == "generic") != (specificity == "generic"):
        raise ValueError(f"Engine {name} generic focus and generic specificity must appear together")
    if focus != "generic" and focus not in support["gpu"]:
        raise ValueError(f"Engine {name} focus {focus} must be listed in gpu")
    targets = _targets(raw, name, specificity)
    moe_optimized = raw.get("moe_optimized")
    if not isinstance(moe_optimized, bool):
        raise ValueError(f"Engine {name} moe_optimized must be true or false")
    return focus, specificity, targets, moe_optimized


def _entry(raw: object, index: int) -> Engine:
    if not isinstance(raw, dict):
        raise ValueError(f"Engine {index} must be a mapping")
    missing = [field for field in REQUIRED if not raw.get(field)]
    if missing:
        raise ValueError(f"Engine {index} is missing: {', '.join(missing)}")
    status = str(raw["status"])
    if status not in {item.value for item in EngineStatus}:
        raise ValueError(f"Engine {index} has an undeclared status: {status}")
    if status in EXPLAINED and not (raw.get("cause") and raw.get("revisit")):
        raise ValueError(f"Engine {index} is {status}, so it needs both cause and revisit")
    support = {}
    for field, allowed in (("os", OPERATING_SYSTEMS), ("gpu", GPU_VENDORS), ("builds", BUILD_KINDS)):
        listed = raw.get(field) or []
        if not isinstance(listed, list) or any(name not in allowed for name in listed):
            raise ValueError(f"Engine {index} {field} must list only: {', '.join(allowed)}")
        support[field] = tuple(name for name in allowed if name in listed)
    name = str(raw["engine"])
    family = str(raw.get("family") or "llm")
    if family not in ("llm", "speech", "media"):
        raise ValueError(f"Engine {name} family must be llm, speech or media")
    purposes_raw = raw.get("purposes") or []
    if not isinstance(purposes_raw, list) or any(
        not isinstance(item, str) or not item.strip() for item in purposes_raw
    ):
        raise ValueError(f"Engine {name} purposes must be a list of non-empty strings")
    purposes = tuple(item.strip() for item in purposes_raw)
    if len(set(purposes)) != len(purposes):
        raise ValueError(f"Engine {name} purposes must not repeat")
    focus, specificity, targets, moe_optimized = _classification(raw, name, support)
    variants = _variants(raw, name, status, support)
    return Engine(
        engine=name,
        status=EngineStatus(status),
        evidence=str(raw["evidence"]),
        focus=focus,
        specificity=specificity,
        moe_optimized=moe_optimized,
        family=family,
        purposes=purposes,
        backends=str(raw["backends"]) if raw.get("backends") else None,
        as_of=str(raw["as_of"]) if raw.get("as_of") else None,
        note=str(raw["note"]) if raw.get("note") else None,
        cause=str(raw["cause"]) if raw.get("cause") else None,
        revisit=str(raw["revisit"]) if raw.get("revisit") else None,
        source=str(raw["source"]) if raw.get("source") else None,
        repo=str(raw["repo"]) if raw.get("repo") else None,
        links=_engine_links(raw, name),
        model_format=_model_format(raw, name),
        model_sources=_url_list(raw, "model_sources", name),
        os=support["os"],
        gpu=support["gpu"],
        builds=support["builds"],
        targets=targets,
        variants=variants,
    )


def _document() -> dict[str, Any]:
    raw = yaml.safe_load(RECORDS_PATH.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("Inference engines must be a mapping with engines and default_stack")
    return raw


def default_stack_data() -> dict[str, Any]:
    """The default coding stack block from the one inference engine YAML."""
    raw = _document().get("default_stack")
    if not isinstance(raw, dict):
        raise ValueError("inference_engines.yaml is missing default_stack")
    return raw


def engines(family: str | None = None) -> list[Engine]:
    """Every engine record, optionally filtered by family."""
    raw = _document().get("engines")
    if not isinstance(raw, list):
        raise ValueError("inference_engines.yaml engines must be a list")
    records = [_entry(item, index) for index, item in enumerate(raw, start=1)]
    return records if family is None else [entry for entry in records if entry.family == family]


def _named(engine: str) -> Engine | None:
    """The record for one engine, or None when it has never been added."""
    return next((entry for entry in engines() if entry.engine == engine), None)


def _matching_variant(
    engine: Engine, *, os: str | None = None, build: str | None = None, gpu: str | None = None
) -> EngineVariant | None:
    """The most specific variant matching a scope, or None when the row status applies."""
    matches = [
        variant
        for variant in engine.variants
        if (variant.os is None or os is None or variant.os == os)
        and (variant.build is None or build is None or variant.build == build)
        and (variant.gpu is None or gpu is None or variant.gpu == gpu)
    ]
    if not matches:
        return None
    return max(
        matches, key=lambda variant: sum(getattr(variant, field) is not None for field in ("os", "build", "gpu"))
    )


def status_for(
    engine: Engine, *, os: str | None = None, build: str | None = None, gpu: str | None = None
) -> EngineStatus:
    """Resolve a scope's status. the most specific matching variant wins over the row status."""
    variant = _matching_variant(engine, os=os, build=build, gpu=gpu)
    return engine.status if variant is None else variant.status


def is_active(engine: Engine, *, os: str | None = None, build: str | None = None, gpu: str | None = None) -> bool:
    """Whether one engine is active in a scope. only `working` is active."""
    return status_for(engine, os=os, build=build, gpu=gpu) is EngineStatus.WORKING


def inactive_reason(engine: Engine, *, os: str | None = None, build: str | None = None, gpu: str | None = None) -> str:
    """Why one engine is inactive in a scope, or empty when it is active."""
    if is_active(engine, os=os, build=build, gpu=gpu):
        return ""
    variant = _matching_variant(engine, os=os, build=build, gpu=gpu)
    if variant is not None:
        return variant.cause or variant.evidence
    return engine.cause or engine.revisit or engine.evidence
