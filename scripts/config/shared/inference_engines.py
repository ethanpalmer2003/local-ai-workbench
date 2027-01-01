"""Which LLM inference engines this host has, and where each one stands.

One record per engine project, so membership and status are read from here instead of being restated
on a benchmark page. A record is either selected and serving, or it is not, and the status says which.
a status that is behind, paused, blocked or broken must say why and what would change it. A serving one has neither
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from scripts.config.shared.yaml_records import load_records

RECORDS_PATH = Path(__file__).with_name("inference_engines.yaml")
REQUIRED = ("engine", "status", "evidence", "builds")
OPERATING_SYSTEMS = ("windows", "linux", "macos")
GPU_VENDORS = ("amd", "nvidia", "intel", "apple", "cpu")
BUILD_KINDS = ("vulkan", "rocm", "cuda", "hrx")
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
    backends: str | None = None
    as_of: str | None = None
    note: str | None = None
    cause: str | None = None
    revisit: str | None = None
    source: str | None = None
    repo: str | None = None
    links: tuple[str, ...] = ()
    os: tuple[str, ...] = ()
    gpu: tuple[str, ...] = ()
    builds: tuple[str, ...] = ()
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


def _engine_links(raw: dict[str, object], name: str) -> tuple[str, ...]:
    listed = raw.get("links") or []
    if not isinstance(listed, list) or any(
        not isinstance(item, str) or not item.startswith(("http://", "https://")) for item in listed
    ):
        raise ValueError(f"Engine {name} links must be a list of http(s) URLs")
    return tuple(listed)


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
    variants = _variants(raw, name, status, support)
    return Engine(
        engine=name,
        status=EngineStatus(status),
        evidence=str(raw["evidence"]),
        backends=str(raw["backends"]) if raw.get("backends") else None,
        as_of=str(raw["as_of"]) if raw.get("as_of") else None,
        note=str(raw["note"]) if raw.get("note") else None,
        cause=str(raw["cause"]) if raw.get("cause") else None,
        revisit=str(raw["revisit"]) if raw.get("revisit") else None,
        source=str(raw["source"]) if raw.get("source") else None,
        repo=str(raw["repo"]) if raw.get("repo") else None,
        links=_engine_links(raw, name),
        os=support["os"],
        gpu=support["gpu"],
        builds=support["builds"],
        variants=variants,
    )


def engines() -> list[Engine]:
    """Every engine record, validated so a typo cannot pass as a status."""
    return load_records(RECORDS_PATH, "Engines", _entry)


def _named(engine: str) -> Engine | None:
    """The record for one engine, or None when it has never been added."""
    return next((entry for entry in engines() if entry.engine == engine), None)


def _status_for(
    engine: Engine, *, os: str | None = None, build: str | None = None, gpu: str | None = None
) -> EngineStatus:
    """Resolve a scope's status. the most specific matching variant wins over the row status."""
    matches = [
        variant
        for variant in engine.variants
        if (variant.os is None or os is None or variant.os == os)
        and (variant.build is None or build is None or variant.build == build)
        and (variant.gpu is None or gpu is None or variant.gpu == gpu)
    ]
    if not matches:
        return engine.status
    return max(
        matches, key=lambda variant: sum(getattr(variant, field) is not None for field in ("os", "build", "gpu"))
    ).status
