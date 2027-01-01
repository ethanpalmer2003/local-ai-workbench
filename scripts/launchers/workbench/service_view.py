"""Workbench service readiness rows derived from the owned endpoint catalogue."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict

import requests

from scripts.launchers import launch_util
from scripts.launchers.workbench.cache import cached
from scripts.launchers.workbench.endpoints import LISTENER_ENDPOINTS, ServiceEndpoint, service_categories
from scripts.shared.processes import ready_url
from scripts.shared.wait import http_ready

ListenerMap = dict[int, list[int]]


ListenerFinder = Callable[..., ListenerMap]


ReadyProbe = Callable[[tuple[str, ServiceEndpoint]], bool]


LoadedProbe = Callable[[tuple[str, ServiceEndpoint]], bool | None]


FrameworkProbe = Callable[[tuple[str, ServiceEndpoint]], bool | None]


LAZY_MODEL_SERVICES = frozenset({"llamacpp", "polystrata", "audiocpp", "sdcpp", "comfyui", "openwebui"})


class ServiceRow(TypedDict):
    id: str
    category: list[str]
    port: int
    internal_port: int | None
    ready: bool
    listening: bool
    listener_kind: str
    framework_loaded: bool | None
    loaded: bool | None
    pid: int | None
    launch: str


def _ready(item: tuple[str, ServiceEndpoint]) -> bool:
    """One service's readiness probe, run beside the others instead of one after another."""
    _service_id, endpoint = item
    url = ready_url(endpoint.backend, endpoint.port) if endpoint.backend else f"http://127.0.0.1:{endpoint.port}/"
    return http_ready(url, timeout=0.4)


def _lazy_health(item: tuple[str, ServiceEndpoint]) -> dict[str, object] | None:
    service_id, endpoint = item
    if service_id not in LAZY_MODEL_SERVICES:
        return None
    try:
        response = requests.get(f"http://127.0.0.1:{endpoint.port}/health", timeout=0.4)
        if not response.ok:
            return None
        payload = response.json()
    except (requests.RequestException, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _framework_loaded(item: tuple[str, ServiceEndpoint]) -> bool | None:
    """Whether a lazy proxy has its framework backend process running."""
    service_id, endpoint = item
    if service_id == "koboldcpp":
        port = endpoint.internal_port
        return bool(port and http_ready(ready_url("koboldcpp", port), timeout=0.4))
    payload = _lazy_health(item)
    if payload is None:
        return None
    backend = payload.get("backend")
    return backend == "loaded" if isinstance(backend, str) else None


def _loaded_state(item: tuple[str, ServiceEndpoint]) -> bool | None:
    """Whether the model weights are loaded. ComfyUI loads models per workflow, so unknown while up."""
    service_id, _endpoint = item
    if service_id not in LAZY_MODEL_SERVICES:
        return None
    framework = _framework_loaded(item)
    if service_id == "comfyui":
        return False if framework is False else None
    return framework


def service_rows() -> list[ServiceRow]:
    """Configured services and their current readiness, without starting or stopping anything.

    Readiness probing is the expensive part, so bursts of page loads share one 15-second result.
    Workbench actions invalidate it explicitly, so post-action reads are never stale.
    """
    return cached("services", 15, _service_rows)


def _service_rows(
    *,
    listening: ListenerFinder | None = None,
    ready_probe: ReadyProbe | None = None,
    loaded_probe: LoadedProbe | None = None,
    framework_probe: FrameworkProbe | None = None,
) -> list[ServiceRow]:
    finder = launch_util.listening_pids_by_port if listening is None else listening
    probe = _ready if ready_probe is None else ready_probe
    loaded_probe_fn = _loaded_state if loaded_probe is None else loaded_probe
    framework_probe_fn = _framework_loaded if framework_probe is None else framework_probe
    listeners = finder(endpoint.port for endpoint in LISTENER_ENDPOINTS.values())
    custom = ready_probe is not None or loaded_probe is not None or framework_probe is not None
    if custom:
        active = list(LISTENER_ENDPOINTS.items())
        ready, loaded, framework = {}, {}, {}
    else:
        active = [item for item in LISTENER_ENDPOINTS.items() if listeners.get(item[1].port)]
        ready = dict.fromkeys(LISTENER_ENDPOINTS, False)
        loaded = dict.fromkeys(LISTENER_ENDPOINTS)
        framework = {service_id: False if service_id == "koboldcpp" else None for service_id in LISTENER_ENDPOINTS}
    if active:
        ids = [service_id for service_id, _endpoint in active]
        with ThreadPoolExecutor(max_workers=len(active)) as pool:
            ready.update(zip(ids, pool.map(probe, active), strict=True))
            loaded.update(zip(ids, pool.map(loaded_probe_fn, active), strict=True))
            framework.update(zip(ids, pool.map(framework_probe_fn, active), strict=True))
    return [
        {
            "id": service_id,
            "category": list(service_categories(service_id)),
            "port": endpoint.port,
            "internal_port": endpoint.internal_port,
            "ready": ready[service_id],
            "listening": bool(listeners.get(endpoint.port)),
            "listener_kind": endpoint.listener_kind,
            "framework_loaded": framework[service_id],
            "loaded": loaded[service_id],
            "pid": (listeners.get(endpoint.port) or [None])[0],
            "launch": endpoint.launch,
        }
        for service_id, endpoint in LISTENER_ENDPOINTS.items()
    ]
