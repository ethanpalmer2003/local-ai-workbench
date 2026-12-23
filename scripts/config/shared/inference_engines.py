"""Which LLM inference engines this host has, and where each one stands.

One record per engine project, so membership and status are read from here instead of being restated
on a benchmark page. A record is either selected and serving, or it is not, and the status says which.
a status that parks an engine must say why and what would change it. A serving one has neither
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from scripts.config.shared.yaml_records import load_records

RECORDS_PATH = Path(__file__).with_name("inference_engines.yaml")
REQUIRED = ("engine", "status", "evidence")
OPERATING_SYSTEMS = ("windows", "linux")
PARKED = frozenset({"broken", "blocked", "parked"})


class EngineStatus(str, Enum):
    """Where an engine stands: serving here, faulted, unsupported, queued, untested, or measured behind."""

    WORKING = "working"
    BROKEN = "broken"
    BLOCKED = "blocked"
    UNTESTED = "untested"
    TRIAL = "trial"
    PARKED = "parked"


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
    os: tuple[str, ...] = ()


def _entry(raw: object, index: int) -> Engine:
    if not isinstance(raw, dict):
        raise ValueError(f"Engine {index} must be a mapping")
    missing = [field for field in REQUIRED if not raw.get(field)]
    if missing:
        raise ValueError(f"Engine {index} is missing: {', '.join(missing)}")
    status = str(raw["status"])
    if status not in {item.value for item in EngineStatus}:
        raise ValueError(f"Engine {index} has an undeclared status: {status}")
    if status in PARKED and not (raw.get("cause") and raw.get("revisit")):
        raise ValueError(f"Engine {index} is {status}, so it needs both cause and revisit")
    raw_os = raw.get("os") or []
    if not isinstance(raw_os, list) or any(name not in OPERATING_SYSTEMS for name in raw_os):
        raise ValueError(f"Engine {index} os must list only: {', '.join(OPERATING_SYSTEMS)}")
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
        os=tuple(name for name in OPERATING_SYSTEMS if name in raw_os),
    )


def engines() -> list[Engine]:
    """Every engine record, validated so a typo cannot pass as a status."""
    return load_records(RECORDS_PATH, "Engines", _entry)


def _named(engine: str) -> Engine | None:
    """The record for one engine, or None when it has never been added."""
    return next((entry for entry in engines() if entry.engine == engine), None)
