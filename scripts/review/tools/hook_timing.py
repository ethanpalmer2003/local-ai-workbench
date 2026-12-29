"""Wall-time logging and slow notices for the commit and push hooks.

Each hook records its elapsed seconds in the shared cache while a stage runs. Finishing appends
the total and slowest parts to the stage history: the last ten commit and push runs, plus every
full-run push retained without trimming. Thresholds live beside the shared configuration files.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from scripts.config import project_config as project_cfg
from scripts.shared.io import atomic
from scripts.tools import push_schedule

DEFAULTS = {"commit_seconds": 20.0, "push_seconds": 20.0, "top_parts": 5}
HISTORY_LIMIT = 10


def _settings() -> dict[str, Any]:
    """Thresholds from the shared config, with defaults when the file is missing or malformed."""
    values = dict(DEFAULTS)
    try:
        loaded = yaml.safe_load(project_cfg.HOOK_TIMING_CONFIG.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        loaded = None
    if isinstance(loaded, dict):
        values.update(loaded)
    return values


def _active_path(stage: str) -> Path:
    """The in-progress state file for one hook stage."""
    return project_cfg.SHARED_CACHE_DIR / f"hook-timing-active-{stage}.json"


def _history_path(stage: str) -> Path:
    """The latest ten completed runs for one hook stage."""
    return project_cfg.SHARED_LOGS_DIR / f"hook-timing-{stage}.json"


def _full_history_path() -> Path:
    """Every completed full-run push, retained without trimming."""
    return project_cfg.SHARED_LOGS_DIR / "hook-timing-full.json"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic.write_text(path, json.dumps(data, indent=1) + "\n")


def _history_records(path: Path) -> list[dict[str, Any]]:
    """Completed records from a history file, accepting the old single-record format."""
    loaded = _read_json(path)
    if not loaded:
        return []
    records = loaded.get("records")
    if isinstance(records, list):
        return [item for item in records if isinstance(item, dict)]
    return [loaded] if "stage" in loaded else []


def _full_marker() -> list[Any]:
    """The push-schedule state that changes when a full run completes."""
    return [push_schedule.last_full_commit(), push_schedule.last_full_time()]


def begin(stage: str, *, fresh: bool = False) -> dict[str, Any]:
    """Start a hook stage, reusing an active run unless *fresh* asks to restart it."""
    current = None if fresh else _read_json(_active_path(stage))
    if current and current.get("stage") == stage and "started_at" in current and not current.get("finished_at"):
        return current
    data: dict[str, Any] = {"stage": stage, "started_at": time.time(), "parts": []}
    if stage == "push":
        data["full_marker"] = _full_marker()
    _write_json(_active_path(stage), data)
    return data


def add(stage: str, name: str, seconds: float) -> None:
    """Record one named part of the current hook stage."""
    data = _read_json(_active_path(stage))
    if not data or data.get("stage") != stage or data.get("finished_at") or "started_at" not in data:
        data = begin(stage)
    parts = data.setdefault("parts", [])
    if isinstance(parts, list):
        parts.append({"name": name, "seconds": round(float(seconds), 2)})
    _write_json(_active_path(stage), data)


def finish(stage: str) -> dict[str, Any] | None:
    """Append the stage total and slowest parts to history. announce when the configured limit is exceeded."""
    data = _read_json(_active_path(stage))
    if not data or data.get("stage") != stage or "started_at" not in data:
        return None
    total = max(0.0, time.time() - float(data["started_at"]))
    parts = data.get("parts")
    entries = [item for item in parts if isinstance(item, dict)] if isinstance(parts, list) else []
    accounted = sum(float(item.get("seconds", 0)) for item in entries)
    if total - accounted > 0.05:
        entries.append({"name": "other", "seconds": round(total - accounted, 2)})
    entries.sort(key=lambda item: float(item.get("seconds", 0)), reverse=True)
    settings = _settings()
    threshold = float(settings.get(f"{stage}_seconds", DEFAULTS.get(f"{stage}_seconds", 20.0)))
    top = int(settings.get("top_parts", 5))
    summary: dict[str, Any] = {
        "stage": stage,
        "started_at": data["started_at"],
        "finished_at": time.time(),
        "total_seconds": round(total, 2),
        "threshold_seconds": threshold,
        "over_threshold": total >= threshold,
        "parts": entries,
        "slowest": entries[:top],
        "full_run": stage == "push" and data.get("full_marker") != _full_marker(),
    }
    history = _history_records(_history_path(stage))
    history.append(summary)
    _write_json(_history_path(stage), {"records": history[-HISTORY_LIMIT:]})
    if summary["full_run"]:
        full = _history_records(_full_history_path())
        full.append(summary)
        _write_json(_full_history_path(), {"records": full})
    _write_json(_active_path(stage), summary)
    if total >= threshold:
        text = ", ".join(f"{item['name']} {float(item.get('seconds', 0)):.1f}s" for item in entries[:top])
        print(f"[SLOW] {stage} {total:.1f}s exceeds {threshold:g}s; slowest: {text}", flush=True)
    return summary


def _run_command(stage: str, name: str, command: list[str]) -> int:
    """Run one child hook command and record its elapsed seconds."""
    begin(stage)
    if command and command[0] in {"python", "python3"}:
        command = [sys.executable, *command[1:]]
    started = time.perf_counter()
    try:
        status = subprocess.run(command, check=False).returncode
    finally:
        add(stage, name, time.perf_counter() - started)
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "finish"))
    parser.add_argument("stage", choices=("commit", "push"))
    parser.add_argument("name", nargs="?")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.action == "finish":
        finish(args.stage)
        return 0
    if not args.name:
        parser.error("run needs a part name")
    command = list(args.command)
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        parser.error("run needs a command")
    return _run_command(args.stage, args.name, command)


if __name__ == "__main__":
    raise SystemExit(main())
