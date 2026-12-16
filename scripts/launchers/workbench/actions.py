"""Explicit workbench actions: owned service start/stop and per-service model load/unload.

Only processes this workbench started are stopped here. One started by a batch or another
  launcher is external and stays untouched.
"""

import threading
from collections.abc import Callable
from subprocess import Popen
from typing import Any

import requests

from scripts.config import launcher_speech as speech_cfg
from scripts.config.audiocpp import server as audio_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.launchers import launch_all, launch_util
from scripts.launchers.asr.server import DispatchServer, make_handler
from scripts.launchers.asr.shared import stages as speech_stages
from scripts.launchers.asr.shared import workspace as speech_workspace
from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime
from scripts.launchers.llamacpp import language_practice
from scripts.launchers.sdcpp import proxy as sdcpp_proxy
from scripts.launchers.shared.services.process import stop_owned
from scripts.launchers.workbench import api
from scripts.shared.execution_context import execution_context
from scripts.shared.wait import http_ready, wait_ready

_owned: dict[str, Popen[Any]] = {}
_state_lock = threading.RLock()
_action_lock = threading.Lock()
_practice_handler_class: type | None = None
_practice_dispatch_server: DispatchServer | None = None
_practice_runtime: Any = None
_practice_sessions: Any = None

SERVICE_ACTIONS = ("start", "stop", "load", "unload")


def _managed(service_id: str) -> tuple[str, Callable[[], Any]]:
    launches = launch_all.service_launches(include_disabled=True, include_kobold=True)
    if service_id not in launches:
        raise ValueError(f"{service_id} is not started by the stack launcher")
    return launches[service_id]


def _url(service_id: str, *, internal: bool = False) -> str:
    endpoint = api.SERVICE_ENDPOINTS[service_id]
    port = endpoint.internal_port if internal else endpoint.port
    if port is None:
        raise ValueError(f"{service_id} has no internal port")
    return f"http://127.0.0.1:{port}"


def _post(url: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    response = requests.post(url + path, json=payload, timeout=120)
    if not response.ok:
        raise RuntimeError(f"{path} answered {response.status_code}: {response.text[:200]}")
    return response.json() if response.content else {}


def _audio_model() -> dict[str, Any]:
    models = audio_cfg.read()["models"]
    return next(model for model in models if model["id"] == speech_cfg.AUDIOCPP_SERVICE.model)


def _audio_load() -> None:
    _post(_url("audiocpp", internal=True), "/v1/models/load", _audio_model())


def _audio_unload() -> None:
    _post(_url("audiocpp", internal=True), "/v1/models/unload", {"id": _audio_model()["id"]})


def _sd_load() -> None:
    sdcpp_proxy.load_model()


def _sd_unload() -> None:
    _post(_url("sdcpp", internal=True), "/sdcpp/v1/models/unload", {})


MODEL_ACTIONS: dict[str, tuple[Callable[[], None], Callable[[], None]]] = {
    "audiocpp": (_audio_load, _audio_unload),
    "sdcpp": (_sd_load, _sd_unload),
}


def _state(service_id: str) -> dict[str, Any]:
    _managed(service_id)
    with _state_lock:
        process = _owned.get(service_id)
        if process is not None and process.poll() is not None:
            process = _owned.pop(service_id, None)
        owned = process is not None
        pid = process.pid if process is not None else None
    supported = ["start", "stop"]
    if service_id in MODEL_ACTIONS:
        supported += ["load", "unload"]
    return {"id": service_id, "owned": owned, "pid": pid, "actions": supported}


def snapshot() -> list[dict[str, Any]]:
    return [
        _state(service_id) for service_id in launch_all.service_launches(include_disabled=True, include_kobold=True)
    ]


def _teardown_practice() -> None:
    """Close the hosted workspace runtime and sessions. Idempotent. Also the dispatch stop callback."""
    global _practice_dispatch_server, _practice_handler_class, _practice_runtime, _practice_sessions
    with _state_lock:
        runtime, sessions = _practice_runtime, _practice_sessions
        _practice_dispatch_server = None
        _practice_handler_class = None
        _practice_runtime = None
        _practice_sessions = None
    if sessions is not None:
        sessions.close()
    if runtime is not None:
        runtime.close()


def _ensure_practice() -> None:
    """Build the hosted speech workspace once, in this process. Selection restarts rebuild it on next use."""
    global _practice_dispatch_server, _practice_handler_class, _practice_runtime, _practice_sessions
    with _state_lock:
        if _practice_handler_class is not None:
            return
        controls = speech_workspace.saved_controls()
        runtime = PracticeRuntime(
            controls,
            language_practice.start_chat,
            execution_context(),
            False,
            language_practice.start_image,
            language_practice.start_comfyui,
        )
        try:
            handler, sessions = make_handler(
                controls.engine, runtime.chat_url(), runtime.speech_url(), controls, runtime
            )
            runtime.persist()
        except BaseException:
            runtime.close()
            raise
        _practice_runtime, _practice_sessions, _practice_handler_class = runtime, sessions, handler
        _practice_dispatch_server = DispatchServer(_teardown_practice)


def practice_catalog() -> dict[str, Any]:
    """Speech model catalog, or an empty-shape response when the workspace is still starting."""
    return _practice_runtime.controls.catalog() if _practice_runtime is not None else {}


def practice_stage(mode: str, stage: str) -> dict[str, Any]:
    """Set one speech stage mode in the hosted workspace, then answer its lifecycle snapshot."""
    if _practice_runtime is None:
        raise RuntimeError("speech workspace is still starting")
    return speech_stages.change(_practice_runtime, {"stage": stage, "mode": mode}, _practice_sessions)


def practice_stage_priority(priority: int, stage: str) -> dict[str, Any]:
    """Set one speech stage eviction priority, then answer its lifecycle snapshot."""
    if _practice_runtime is None:
        raise RuntimeError("speech workspace is still starting")
    return speech_stages.change_priority(_practice_runtime, {"stage": stage, "priority": priority})


def practice_priority_order(order: list[str]) -> dict[str, Any]:
    """Set speech stage eviction order from evicted first to kept longest."""
    if _practice_runtime is None:
        raise RuntimeError("speech workspace is still starting")
    return speech_stages.change_priority_order(_practice_runtime, order)


def practice_combination(name: str) -> dict[str, Any]:
    """Select the combination's model picks without changing modes or loading stages."""
    if _practice_runtime is None:
        raise RuntimeError("speech workspace is still starting")
    return speech_stages.select_combination(_practice_runtime, name, _practice_sessions)


def practice_load_combination(name: str) -> dict[str, Any]:
    """Select the combination's model picks, apply its stage modes and load its resident stages."""
    if _practice_runtime is None:
        raise RuntimeError("speech workspace is still starting")
    picks = speech_stages.combination_picks(name)
    _practice_runtime.select(picks, lambda: _practice_sessions.reset(_practice_runtime.controls.engine))
    return speech_stages.apply_combination(_practice_runtime, name, _practice_sessions)


def practice_default() -> dict[str, Any]:
    """Reset model picks to the plain workbench defaults."""
    if _practice_runtime is None:
        raise RuntimeError("speech workspace is still starting")
    return speech_stages.reset_default(_practice_runtime, _practice_sessions)


def practice_lifecycle() -> dict[str, Any]:
    """Lifecycle snapshot of the hosted workspace plus the Strata coding profile model it does not own."""
    payload: dict[str, Any] = _practice_runtime.snapshot() if _practice_runtime is not None else {"loaded": False}
    payload["coding_model"] = coding_clients.DEFAULT_CODING_AGENT_MODEL
    return payload


def practice_hosted() -> bool:
    """Whether the speech workspace handler is hosted in this process."""
    return _practice_handler_class is not None


def practice_handler() -> tuple[type, DispatchServer] | None:
    """The hosted speech workspace handler and its dispatch server, or None when not hosted."""
    if _practice_handler_class is None or _practice_dispatch_server is None:
        return None
    return _practice_handler_class, _practice_dispatch_server


def autostart_practice() -> None:
    """Build the hosted speech workspace at workbench startup. It is part of the workbench, not a managed service."""
    try:
        _ensure_practice()
    except Exception as error:
        print(f"[FAIL] speech workspace autostart failed: {error}", flush=True)


def start(service_id: str) -> dict[str, Any]:
    title, launch = _managed(service_id)
    endpoint = api.SERVICE_ENDPOINTS[service_id]
    with _state_lock:
        process = _owned.get(service_id)
        if process is not None and process.poll() is None:
            return _state(service_id)
        ports = [endpoint.port]
        if endpoint.internal_port is not None:
            ports.append(endpoint.internal_port)
        busy = next((port for port in ports if launch_util.port_listening(port)), None)
        if busy is not None:
            raise RuntimeError(
                f"{service_id} is already listening on port {busy}; "
                "it was not started by the workbench and is left alone"
            )
        process = launch()
        if process is None:
            raise RuntimeError(f"{title} was reused by its launcher and is not owned by the workbench")
        _owned[service_id] = process
    try:
        wait_ready(
            lambda: http_ready(api.service_endpoint(service_id), strict=True),
            120,
            label=title,
            process=process,
            interval=0.5,
        )
    except BaseException:
        _stop_process(service_id)
        raise
    return _state(service_id)


def _stop_process(service_id: str) -> None:
    with _state_lock:
        process = _owned.pop(service_id, None)
    if process is not None:
        title, _launch = _managed(service_id)
        stop_owned(process, title=title)


def _unload_quietly(service_id: str) -> None:
    actions = MODEL_ACTIONS.get(service_id)
    if actions is None:
        return
    try:
        actions[1]()
    except Exception as error:
        print(f"[workbench] {service_id} unload before stop failed: {error}")


def stop(service_id: str) -> dict[str, Any]:
    _managed(service_id)
    with _state_lock:
        process = _owned.get(service_id)
        if process is None or process.poll() is not None:
            _owned.pop(service_id, None)
            raise RuntimeError(f"{service_id} is not owned by the workbench; it was left running")
    _unload_quietly(service_id)
    _stop_process(service_id)
    return _state(service_id)


def load(service_id: str) -> dict[str, Any]:
    _managed(service_id)
    actions = MODEL_ACTIONS.get(service_id)
    if actions is None:
        raise ValueError(f"{service_id} has no model load route; start or stop it instead")
    actions[0]()
    return _state(service_id)


def unload(service_id: str) -> dict[str, Any]:
    _managed(service_id)
    actions = MODEL_ACTIONS.get(service_id)
    if actions is None:
        raise ValueError(f"{service_id} has no model unload route; stop it instead")
    actions[1]()
    return _state(service_id)


def start_many(service_ids: list[str]) -> dict[str, Any]:
    """Start several managed services one after another. One failure does not stop the rest."""
    selected = list(dict.fromkeys(service_ids))
    if not selected:
        raise ValueError("No services selected")
    if not _action_lock.acquire(blocking=False):
        raise BlockingIOError("Another workbench action is running")
    try:
        print(f"[workbench] start-many {','.join(selected)}", flush=True)
        results: list[dict[str, Any]] = []
        for service_id in selected:
            try:
                results.append({"id": service_id, "state": start(service_id)})
            except Exception as error:
                results.append({"id": service_id, "error": str(error)})
        api.invalidate_caches()
        return {"results": results}
    finally:
        _action_lock.release()


def perform(service_id: str, action: str) -> dict[str, Any]:
    """Run one allowlisted action. A second action while one runs is refused."""
    runners: dict[str, Callable[[str], dict[str, Any]]] = {"start": start, "stop": stop, "load": load, "unload": unload}
    if action not in runners:
        raise ValueError(f"Unknown action: {action}")
    if not _action_lock.acquire(blocking=False):
        raise BlockingIOError("Another workbench action is running")
    try:
        print(f"[workbench] {action} {service_id}", flush=True)
        result = runners[action](service_id)
        api.invalidate_caches()
        return result
    finally:
        _action_lock.release()
