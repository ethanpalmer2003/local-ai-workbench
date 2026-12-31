"""Schedule the periodic full runs on push.

Commit hooks stay scoped to the staged change. Every push runs the scoped gate and suite
over its range, reusing green verdicts. When the push or elapsed-time window below is due,
the pre-push hook runs the whole-tree full gate and suite once for that HEAD. A completed
full run imposes a minimum interval between repeats. Fast periodic sections ignore that
interval and run on their own window. State is keyed by HEAD so the two parts count one
push once, and a failed full run stays due.
"""

import json
import time
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared import file_sets
from scripts.shared.io import atomic

FULL_RUN_PUSHES = 20
FULL_RUN_SECONDS = 24 * 60 * 60
FULL_RUN_MIN_SECONDS = 24 * 60 * 60
STATE_NAME = "full-run.json"


@dataclass(frozen=True)
class PushSchedule:
    due: bool
    pushes: int
    last_full_at: float | None
    head: str
    last_full_commit: str | None = None
    fast_due: bool = False
    fast_pushes: int = 0


def _state_path() -> Path:
    return project_cfg.SHARED_STATE_DIR / STATE_NAME


def _head() -> str:
    return (file_sets.git_text_or_none("rev-parse", "HEAD") or "").strip()


def _read(path: Path) -> dict[str, object]:
    return atomic.read_json_object(path)


def _saved_time(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _saved_count(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value)


def _write(path: Path, state: dict[str, object]) -> None:
    atomic.write_text(path, json.dumps(state, indent=1) + "\n")


def _begin_push(now: float | None = None, *, state_file: Path | None = None, head: str | None = None) -> PushSchedule:
    """Count one push for its HEAD and report whether the full gate and suite are due."""
    path = _state_path() if state_file is None else state_file
    head = _head() if head is None else head
    current = time.time() if now is None else now
    state = _read(path)
    pushes = _saved_count(state.get("pushes"))
    fast_pushes = _saved_count(state.get("fast_pushes"))
    last = _saved_time(state.get("last_full_at"))
    last_fast = _saved_time(state.get("last_fast_at"))
    started = _saved_time(state.get("started_at"))
    last_commit = str(state.get("last_full_commit") or "") or None
    retry = state.get("gate_retry")
    if head and state.get("head") == head and isinstance(state.get("due"), bool):
        return PushSchedule(
            bool(state["due"]), pushes, last, head, last_commit, bool(state.get("fast_due")), fast_pushes
        )
    pushes += 1
    fast_pushes += 1
    total_pushes = _saved_count(state.get("total_pushes")) + 1
    if started is None:
        started = current
    anchor = last if last is not None else started
    fast_anchor = last_fast if last_fast is not None else started
    window_due = pushes >= FULL_RUN_PUSHES or current - anchor >= FULL_RUN_SECONDS
    fast_due = fast_pushes >= FULL_RUN_PUSHES or current - fast_anchor >= FULL_RUN_SECONDS
    too_soon = last is not None and current - last < FULL_RUN_MIN_SECONDS
    due = window_due and not too_soon
    _write(
        path,
        {
            "head": head,
            "pushes": pushes,
            "fast_pushes": fast_pushes,
            "total_pushes": total_pushes,
            "last_full_at": last,
            "last_fast_at": last_fast,
            "last_full_commit": last_commit,
            "started_at": started,
            "due": due,
            "fast_due": fast_due,
            "gate_retry": retry if isinstance(retry, list) else [],
        },
    )
    return PushSchedule(due, pushes, last, head, last_commit, fast_due, fast_pushes)


SMOKE_STATE_NAME = "harness-smoke.json"


def _smoke_state_path() -> Path:
    return project_cfg.SHARED_STATE_DIR / SMOKE_STATE_NAME


def _total_pushes(state_file: Path | None = None) -> int:
    state = _read(_state_path() if state_file is None else state_file)
    return _saved_count(state.get("total_pushes"))


def harness_smoke_due(
    now: float | None = None, *, state_file: Path | None = None, push_file: Path | None = None
) -> bool:
    """Whether the model-free harness smoke may run: 24h or 20 pushes since its last run."""
    current = time.time() if now is None else now
    state = _read(_smoke_state_path() if state_file is None else state_file)
    last = _saved_time(state.get("last_run_at"))
    if last is None:
        return True
    elapsed = current - last
    pushes = _total_pushes(push_file) - _saved_count(state.get("last_run_pushes"))
    return elapsed >= FULL_RUN_SECONDS or pushes >= FULL_RUN_PUSHES


def record_harness_smoke(
    now: float | None = None, *, state_file: Path | None = None, push_file: Path | None = None
) -> None:
    """Record one harness smoke run against the current push count."""
    path = _smoke_state_path() if state_file is None else state_file
    current = time.time() if now is None else now
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {"last_run_at": current, "last_run_pushes": _total_pushes(push_file)}
    atomic.write_text(path, json.dumps(state, indent=1) + "\n")


def last_full_commit(*, state_file: Path | None = None) -> str | None:
    """The commit recorded by the last completed full run, or None when no baseline exists."""
    state = _read(_state_path() if state_file is None else state_file)
    return str(state.get("last_full_commit") or "") or None


def last_full_time(*, state_file: Path | None = None) -> float | None:
    """When the last completed full run finished, or None when none is recorded."""
    state = _read(_state_path() if state_file is None else state_file)
    return _saved_time(state.get("last_full_at"))


def _complete_full_run(now: float | None = None, *, state_file: Path | None = None) -> None:
    """Reset the full-run window after the due full gate and full suite both pass."""
    path = _state_path() if state_file is None else state_file
    state = _read(path)
    if not state:
        return
    current = time.time() if now is None else now
    commit = str(state.get("head") or "") or None
    state.update(
        {
            "pushes": 0,
            "fast_pushes": 0,
            "last_full_at": current,
            "last_fast_at": current,
            "last_full_commit": commit,
            "started_at": current,
            "due": False,
            "fast_due": False,
        }
    )
    _write(path, state)


def complete_fast_run(now: float | None = None, *, state_file: Path | None = None) -> None:
    """Reset the fast-periodic window after its sections pass. The full window keeps counting."""
    path = _state_path() if state_file is None else state_file
    state = _read(path)
    if not state:
        return
    current = time.time() if now is None else now
    state.update({"fast_pushes": 0, "last_fast_at": current, "fast_due": False})
    _write(path, state)


def fast_due_now(now: float | None = None, *, schedule: PushSchedule | None = None) -> bool:
    """Whether the fast periodic sections are due, ignoring the full run's minimum interval."""
    current = _begin_push(now) if schedule is None else schedule
    return current.fast_due


def _window_label() -> str:
    """The configured full-run window, for messages that restate it."""
    span = f"{FULL_RUN_SECONDS / 3600:g}h" if FULL_RUN_SECONDS >= 3600 else f"{FULL_RUN_SECONDS / 60:g}m"
    return f"push {FULL_RUN_PUSHES} or {span}"


def _describe(schedule: PushSchedule, now: float | None = None) -> str:
    current = time.time() if now is None else now
    if schedule.last_full_at is None:
        age = "none recorded"
    else:
        age = f"{max(0.0, current - schedule.last_full_at) / 3600:.1f}h ago"
    return f"push {schedule.pushes}/{FULL_RUN_PUSHES}, last full run {age}"


def hook_due(label: str, now: float | None = None, *, schedule: PushSchedule | None = None) -> bool:
    """Print the schedule decision for a pre-push hook and say whether its full check runs.

    A push that is not due still runs the scoped checks over its range. Only the
    whole-tree full run waits for the periodic schedule.
    """
    schedule = _begin_push(now) if schedule is None else schedule
    detail = _describe(schedule, now)
    if schedule.due:
        print(f"[PUSH] {label} due at {detail}: running the full run", flush=True)
        return True
    print(f"[PUSH] {label}: full run not due ({detail}); scoped checks run", flush=True)
    return False


def gate_retry_sections(*, state_file: Path | None = None) -> frozenset[str]:
    """The failed full-gate sections to retry on the next push, when one failed."""
    state = _read(_state_path() if state_file is None else state_file)
    fields = state.get("gate_retry")
    return frozenset(str(field) for field in fields) if isinstance(fields, list) else frozenset()


def record_gate_failure(sections: list[str], *, state_file: Path | None = None) -> None:
    """Remember the failed sections so the next push retries only those sections."""
    path = _state_path() if state_file is None else state_file
    state = _read(path)
    if not state or not sections:
        return
    state["gate_retry"] = sorted(set(sections))
    _write(path, state)


def complete_gate_retry(*, state_file: Path | None = None) -> None:
    """Clear the failed-section retry and close the periodic window after its sections pass."""
    path = _state_path() if state_file is None else state_file
    state = _read(path)
    if not state:
        return
    state["gate_retry"] = []
    _write(path, state)
    _complete_full_run(state_file=path)
