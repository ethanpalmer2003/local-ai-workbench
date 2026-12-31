"""On-demand service ownership, model residency, eviction and phase timing. No framework policy."""

import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from scripts.launchers.shared.services.process import stop_owned

MODES = ("preload", "load_on_first", "per_request", "evictable", "unloaded")
DEFAULT_MODE = "load_on_first"
PRIORITY_VALUES = (1, 2, 3, 4, 5)
STAGES = ("asr", "llm", "image", "tts", "videogen")


class StageDefaults(NamedTuple):
    """One backend stage's title, model category family, eviction priority and selection control."""

    category: str
    priority: int
    selectable: bool
    title: str
    categories: tuple[str, ...]


STAGE_META = {
    "asr": StageDefaults("asr", 1, True, "ASR", ("asr", "asr-multilingual")),
    "tts": StageDefaults("tts", 2, True, "TTS", ("tts", "tts-multilingual")),
    "image": StageDefaults("image", 3, True, "Image", ("image",)),
    "llm": StageDefaults(
        "llm-chat", 4, True, "LLM", ("llm-coding", "llm-multilingual", "llm-chat", "llm-projector", "embedding")
    ),
    "videogen": StageDefaults("videogen", 5, True, "Video", ("videogen",)),
}
STAGE_CATEGORIES = {stage: meta.category for stage, meta in STAGE_META.items()}
STAGE_TITLES = {stage: meta.title for stage, meta in STAGE_META.items()}
STAGE_FAMILIES = {stage: meta.categories for stage, meta in STAGE_META.items()}
SELECT_STAGES = frozenset(stage for stage, meta in STAGE_META.items() if meta.selectable)


def stage_for_category(category: str) -> str | None:
    """The backend stage family that owns one model category."""
    for stage in STAGES:
        if category in STAGE_FAMILIES[stage]:
            return stage
    return None


DEFAULT_PRIORITIES = {stage: meta.priority for stage, meta in STAGE_META.items()}
MODE_TITLES = {
    "preload": "Preload",
    "load_on_first": "Load on first",
    "per_request": "Per request",
    "evictable": "Evictable",
    "unloaded": "Unloaded",
}


@dataclass
class Service:
    start: Callable[[], Any]
    load: Callable[[str], None] | None = None
    unload: Callable[[str], None] | None = None
    process: Any = None
    external: bool = False
    residents: set[str] = field(default_factory=set)


class ServiceLifecycle:
    def __init__(
        self,
        services: dict[str, Service],
        groups: dict[str, str],
        sink: Callable[[dict[str, Any]], None] = lambda event: None,
        models: dict[str, str] | None = None,
        vram: Callable[[], tuple[float, float | None] | None] | None = None,
        estimates: dict[str, float] | None = None,
        on_measured: Callable[[str, float], None] | None = None,
        stop: Callable[[Any], None] | None = None,
        clock: Callable[[], float] | None = None,
        owners: dict[str, str] | None = None,
    ):
        self.services, self.groups, self.sink = services, groups, sink
        self.owners = dict(groups if owners is None else owners)
        self.models = dict(models or {})
        self.vram = vram
        self.on_measured = on_measured
        self._stop = stop
        self.clock = time.perf_counter if clock is None else clock
        self.lock = threading.RLock()
        self.events: list[dict[str, Any]] = []
        self.active = 0
        self.active_stages = dict.fromkeys(groups, 0)
        self.states = dict.fromkeys(groups, "unloaded")
        self.modes = dict.fromkeys(groups, DEFAULT_MODE)
        self.priorities = {stage: DEFAULT_PRIORITIES.get(stage, 3) for stage in groups}
        self.requirements: dict[str, float] = {}
        self.requirement_sources: dict[str, str] = {}
        for stage, value in (estimates or {}).items():
            if stage in groups and value is not None:
                self.requirements[stage] = float(value)
                self.requirement_sources[stage] = "static"

    def event(self, stage: str, phase: str, started: float, **fields):
        service = self.services[self.groups[stage]]
        event = dict(
            id=len(self.events) + 1,
            timestamp=time.time(),
            stage=stage,
            phase=phase,
            model=self.models.get(stage),
            group=self.groups[stage],
            owner=self.owners.get(stage, self.groups[stage]),
            pid=getattr(service.process, "pid", None),
            owned=not service.external,
            duration_ms=(self.clock() - started) * 1000,
            **fields,
        )
        self.events.append(event)
        self.sink(event)

    def _used_mb(self) -> float | None:
        if self.vram is None:
            return None
        try:
            snapshot = self.vram()
        except Exception:
            return None
        return None if snapshot is None else float(snapshot[0])

    def _free_mb(self) -> float | None:
        if self.vram is None:
            return None
        try:
            snapshot = self.vram()
        except Exception:
            return None
        if snapshot is None or snapshot[1] is None:
            return None
        return max(0.0, float(snapshot[1]) - float(snapshot[0]))

    def _refresh_dead(self, stage: str) -> None:
        service = self.services[self.groups[stage]]
        if service.process is None or service.process.poll() is None:
            return
        service.process = None
        service.residents.clear()
        for other, group in self.groups.items():
            if group == self.groups[stage] and self.states[other] != "loading":
                self.states[other] = "unloaded"

    def _eviction_candidate(self, requested: str) -> str | None:
        order = list(self.groups)
        requester = self.priorities.get(requested, 3)
        choices = []
        for other in order:
            if other == requested or self.modes.get(other) != "evictable":
                continue
            if self.priorities.get(other, 3) <= requester:
                continue
            service = self.services[self.groups[other]]
            if service.external or other not in service.residents:
                continue
            if self.active_stages.get(other, 0):
                continue
            choices.append(other)
        if not choices:
            return None
        return min(choices, key=lambda stage: (self.priorities.get(stage, 3), order.index(stage)))

    def _evict(self, stage: str, requested: str) -> None:
        self.release(stage, reason="evicted", evicted_for=requested)

    def _pre_evict(self, stage: str) -> None:
        required = self.requirements.get(stage)
        if required is None:
            return
        free = self._free_mb()
        if free is None or free >= required:
            return
        while free is not None and free < required:
            candidate = self._eviction_candidate(stage)
            if candidate is None:
                raise RuntimeError(
                    f"{stage} needs {required:.0f} MB VRAM but only {free:.0f} MB is free; unload other stages first"
                )
            self._evict(candidate, stage)
            free = self._free_mb()

    def _load_once(self, stage: str) -> None:
        self._refresh_dead(stage)
        service = self.services[self.groups[stage]]
        if stage in service.residents:
            return
        started = self.clock()
        before = self._used_mb()
        self.states[stage] = "loading"
        try:
            if service.process is None and not service.external:
                service.process = service.start()
                service.external = service.process is None
                self.event(
                    stage,
                    "startup_ready",
                    started,
                    reused=service.external,
                    includes_model_load=service.load is None,
                    model_load_ms=None,
                )
            if service.load and not service.external:
                loading = self.clock()
                service.load(stage)
                self.event(stage, "model_load", loading)
            service.residents.add(stage)
            self.states[stage] = "external" if service.external else "loaded"
            after = self._used_mb()
            if not service.external and before is not None and after is not None:
                measured = max(0.0, after - before)
                self.requirements[stage] = measured
                self.requirement_sources[stage] = "measured"
                if self.on_measured is not None:
                    self.on_measured(stage, measured)
        except Exception as error:
            self.states[stage] = "failed"
            self.event(stage, "load_failed", started, error=str(error))
            raise

    def ensure(self, stage: str):
        with self.lock:
            if self.modes.get(stage, "load_on_first") == "unloaded":
                raise RuntimeError(f"{stage.upper()} is unloaded")
            self._refresh_dead(stage)
            service = self.services[self.groups[stage]]
            if stage in service.residents:
                return
            self._pre_evict(stage)
            try:
                self._load_once(stage)
                return
            except Exception as error:
                last_error = error
            while (candidate := self._eviction_candidate(stage)) is not None:
                self._evict(candidate, stage)
                try:
                    self._load_once(stage)
                    return
                except Exception as error:
                    last_error = error
            raise last_error

    @contextmanager
    def use(self, stage: str | None, phase: str = "request"):
        if stage is None:
            yield
            return
        with self.lock:
            self.ensure(stage)
            self.active += 1
            self.active_stages[stage] = self.active_stages.get(stage, 0) + 1
        started = self.clock()
        outcome = "failed"
        try:
            yield
            outcome = "complete"
        finally:
            with self.lock:
                self.active -= 1
                remaining = max(0, self.active_stages.get(stage, 0) - 1)
                self.active_stages[stage] = remaining
                self.event(stage, phase, started, outcome=outcome, excludes_startup=True)
                if remaining == 0 and phase != "session_open" and self.modes.get(stage) == "per_request":
                    service = self.services[self.groups[stage]]
                    if not service.external and stage in service.residents:
                        self.release(stage)

    def release(self, stage: str, reason: str | None = None, evicted_for: str | None = None):
        with self.lock:
            if self.active_stages.get(stage, 0):
                raise RuntimeError("A model request is active; stop capture or wait before unloading")
            service = self.services[self.groups[stage]]
            if service.external:
                raise RuntimeError("This service is reused and not owned by this workspace; it was retained")
            started = self.clock()
            if stage in service.residents and service.unload:
                service.unload(stage)
            service.residents.discard(stage)
            self.states[stage] = "shared resident" if service.residents and not service.unload else "unloaded"
            if not service.residents and service.process is not None:
                self._stop_process(service.process)
                service.process = None
                for other, group in self.groups.items():
                    if group == self.groups[stage]:
                        self.states[other] = "unloaded"
            fields = {}
            if reason is not None:
                fields["reason"] = reason
            if evicted_for is not None:
                fields["evicted_for"] = evicted_for
            self.event(stage, "unload", started, **fields)

    def set_priority(self, stage: str, priority: int) -> None:
        if stage not in self.groups:
            raise ValueError(f"Unknown stage: {stage}")
        if isinstance(priority, bool) or priority not in PRIORITY_VALUES:
            raise ValueError("Priority must be from 1 to 5")
        with self.lock:
            self.priorities[stage] = int(priority)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "stages": {
                    stage: {
                        "state": state,
                        "mode": self.modes.get(stage, "load_on_first"),
                        "priority": self.priorities.get(stage, 3),
                        "required_mb": (round(self.requirements[stage], 1) if stage in self.requirements else None),
                        "requirement_source": self.requirement_sources.get(stage),
                        "group": self.groups[stage],
                        "owner": self.owners.get(stage, self.groups[stage]),
                        "pid": getattr(self.services[self.groups[stage]].process, "pid", None),
                        "owned": not self.services[self.groups[stage]].external,
                    }
                    for stage, state in self.states.items()
                },
                "events": self.events[-100:],
            }

    def _stop_process(self, process: subprocess.Popen[Any]) -> None:
        (stop_owned if self._stop is None else self._stop)(process)

    def close(self):
        for service in self.services.values():
            if service.process is not None:
                self._stop_process(service.process)
                service.process = None
