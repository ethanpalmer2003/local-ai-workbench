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
    os: tuple[str, ...] = ()
    gpu: tuple[str, ...] = ()
    builds: tuple[str, ...] = ()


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
    return Engine(
        engine=str(raw["engine"]),
        status=EngineStatus(status),
        evidence=str(raw["evidence"]),
        backends=str(raw["backends"]) if raw.get("backends") else None,
        as_of=str(raw["as_of"]) if raw.get("as_of") else None,
        note=str(raw["note"]) if raw.get("note") else None,
        cause=str(raw["cause"]) if raw.get("cause") else None,
        revisit=str(raw["revisit"]) if raw.get("revisit") else None,
        source=str(raw["source"]) if raw.get("source") else None,
        repo=str(raw["repo"]) if raw.get("repo") else None,
        os=support["os"],
        gpu=support["gpu"],
        builds=support["builds"],
    )


def engines() -> list[Engine]:
    """Every engine record, validated so a typo cannot pass as a status."""
    return load_records(RECORDS_PATH, "Engines", _entry)


def _named(engine: str) -> Engine | None:
    """The record for one engine, or None when it has never been added."""
    return next((entry for entry in engines() if entry.engine == engine), None)
