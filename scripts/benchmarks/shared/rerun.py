"""Refuse identical benchmark arms unless the caller explicitly asks to rerun them."""

import hashlib
import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg

RECORDS_PATH = project_cfg.component("shared").cache_dir / "benchmark-reruns.json"


def _measurement_key(name: str, settings: Mapping[str, Any]) -> str:
    payload = json.dumps({"name": name, "settings": settings}, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _records(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        payload = json.loads(text)
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    return payload


def _save(path: Path, records: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def check(name: str, settings: Mapping[str, Any], *, rerun: bool = False, path: Path = RECORDS_PATH) -> str:
    """Return the measurement key, refusing an identical recorded arm unless rerun is true."""
    key = _measurement_key(name, settings)
    previous = _records(path).get(key)
    if previous and not rerun:
        raise SystemExit(
            f"[FAIL] identical {name} measurement already recorded at {previous.get('recorded_at')}; "
            "pass --rerun with the consent flag to repeat it."
        )
    return key


def record(name: str, settings: Mapping[str, Any], *, path: Path = RECORDS_PATH) -> None:
    records = _records(path)
    records[_measurement_key(name, settings)] = {
        "name": name,
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _save(path, records)
