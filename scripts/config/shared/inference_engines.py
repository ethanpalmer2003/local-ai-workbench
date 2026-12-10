"""Which LLM inference engines this host has, and where each one stands.

One record per engine project, so membership and status are read from here instead of being restated
on a benchmark page. A record is either selected and serving, or it is not, and the status says which.
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import yaml

RECORDS_PATH = Path(__file__).with_name("inference_engines.yaml")
REQUIRED = ("engine", "status", "evidence")
# a status that parks an engine must say why and what would change it. A serving one has neither
PARKED = frozenset({"broken", "blocked", "parked"})


class EngineStatus(str, Enum):
    """Where an engine stands: serving here, faulted, unsupported, queued, untested, or measured behind."""

    WORKING = "working"
    BROKEN = "broken"
    BLOCKED = "blocked"
    UNTESTED = "untested"
    TRIAL = "trial"
    PARKED = "parked"


class EngineWait(str, Enum):
    """What must change first upstream: a fix, or support for this host's model or route."""

    BROKEN = "broken"
    SUPPORT = "support"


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
    wait: EngineWait | None = None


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
    wait = str(raw["wait"]) if raw.get("wait") else None
    if wait is not None and wait not in {item.value for item in EngineWait}:
        raise ValueError(f"Engine {index} has an undeclared wait: {wait}")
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
        wait=EngineWait(wait) if wait else None,
    )


def engines() -> list[Engine]:
    """Every engine record, validated so a typo cannot pass as a status."""
    raw = yaml.safe_load(RECORDS_PATH.read_text(encoding="utf-8")) or []
    if not isinstance(raw, list):
        raise ValueError("Engines must be a list")
    return [_entry(item, index) for index, item in enumerate(raw, start=1)]


def named(engine: str) -> Engine | None:
    """The record for one engine, or None when it has never been added."""
    return next((entry for entry in engines() if entry.engine == engine), None)
