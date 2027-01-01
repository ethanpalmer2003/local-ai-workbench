"""Explicit workbench actions: owned service start/stop and per-service model load/unload.

Only processes this workbench started are stopped here. One started by a batch or another
  launcher is external and stays untouched.
"""

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from subprocess import Popen
from typing import Any, Protocol

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.speech.both.audiocpp import server as audio_cfg
from scripts.launchers import launch_all, launch_util
from scripts.launchers.llamacpp import language_practice
from scripts.launchers.sdcpp import proxy as sdcpp_proxy
from scripts.launchers.shared.services.process import stop_owned
from scripts.launchers.speech.asr import selector as asr_selector
from scripts.launchers.speech.asr.server import DispatchServer, make_handler
from scripts.launchers.speech.asr.shared import stages as speech_stages
from scripts.launchers.speech.asr.shared import workspace as speech_workspace
from scripts.launchers.speech.asr.shared.practice_runtime import PracticeRuntime
from scripts.launchers.workbench import api, local_listeners
from scripts.shared.execution_context import execution_context
from scripts.shared.wait import http_ready, wait_ready

_owned: dict[str, Popen[Any]] = {}
_hosted: dict[str, "HostedListener"] = {}


class HostedListener(Protocol):
    """One proxy listener hosted on a Workbench thread."""

    thread: threading.Thread

    def stop(self) -> None: ...


_state_lock = threading.RLock()
_action_lock = threading.Lock()
_practice_handler_class: type | None = None
_practice_dispatch_server: DispatchServer | None = None
_practice_runtime: Any = None
_practice_sessions: Any = None

SERVICE_ACTIONS = ("start", "stop", "listener-start", "listener-stop", "load", "unload")
LaunchMap = dict[str, tuple[str, Callable[[], Any]]]
LaunchLookup = Callable[..., LaunchMap]
ModelActionMap = dict[str, tuple[Callable[[], None], Callable[[], None]]]
PostJson = Callable[[str, str, dict[str, Any]], dict[str, Any]]
AudioModel = Callable[[], dict[str, Any]]


@dataclass(frozen=True)
class ActionSeams:
    """Optional launcher, runtime and action collaborators for one workbench action."""

    launches: LaunchLookup | None = None
    port_listening: Callable[[int], bool] | None = None
    wait_ready: Callable[..., Any] | None = None
    http_ready: Callable[..., bool] | None = None
    stop_owned: Callable[..., Any] | None = None
    model_actions: ModelActionMap | None = None
    post: PostJson | None = None
    audio_model: AudioModel | None = None
    saved_controls: Callable[[], Any] | None = None
    practice_runtime: Callable[..., Any] | None = None
    make_handler: Callable[..., Any] | None = None
    start: Callable[[str], dict[str, Any]] | None = None


def _seams(seams: ActionSeams | None) -> ActionSeams:
    return ActionSeams() if seams is None else seams


def _launches(active: ActionSeams) -> LaunchLookup:
    return launch_all.service_launches if active.launches is None else active.launches


def _managed(service_id: str, active: ActionSeams) -> tuple[str, Callable[[], Any]]:
    launches = _launches(active)(include_disabled=True, include_kobold=True)
    if service_id not in launches:
        raise ValueError(f"{service_id} is not started by the stack launcher")
    return launches[service_id]


def _url(service_id: str, internal: bool = False) -> str:
    endpoint = api.LISTENER_ENDPOINTS[service_id]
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


def _audio_dependencies(active: ActionSeams) -> tuple[PostJson, AudioModel]:
    post = _post if active.post is None else active.post
    model = _audio_model if active.audio_model is None else active.audio_model
    return post, model


def _audio_load(active: ActionSeams) -> None:
    post, model = _audio_dependencies(active)
    post(_url("audiocpp"), "/v1/models/load", model())


def _audio_unload(active: ActionSeams) -> None:
    post, model = _audio_dependencies(active)
    post(_url("audiocpp"), "/v1/models/unload", {"id": model()["id"]})


def _sd_load() -> None:
    sdcpp_proxy.load_model()


def _sd_unload(active: ActionSeams) -> None:
    post = _post if active.post is None else active.post
    post(_url("sdcpp"), "/sdcpp/v1/models/unload", {})


def select_sdcpp_profile(profile: str) -> dict[str, Any]:
    """Point the hosted sd.cpp backend at one configured image model profile."""
    if profile not in base_cfg.SDCPP_PROFILES:
        raise ValueError(f"Unknown image model profile: {profile}")
    listener = _hosted_listener("sdcpp", _seams(None))
    backend = getattr(listener, "backend", None)
    select = getattr(backend, "select_profile", None)
    if select is None:
        raise RuntimeError("sd.cpp backend cannot switch model profiles")
    select(profile)
    api.invalidate_caches()
    return _state("sdcpp", _seams(None))


def _model_actions(active: ActionSeams) -> ModelActionMap:
    if active.model_actions is not None:
        return active.model_actions
    return {
        "audiocpp": (lambda: _audio_load(active), lambda: _audio_unload(active)),
        "sdcpp": (_sd_load, lambda: _sd_unload(active)),
    }


def _external_listener(service_id: str) -> bool:
    endpoint = api.LISTENER_ENDPOINTS.get(service_id)
    return endpoint is not None and endpoint.listener_kind == "external"


def _listener_alive(listener: HostedListener | None) -> bool:
    return listener is not None and listener.thread.is_alive()


def _listening(active: ActionSeams) -> Callable[[int], bool]:
    return launch_util.port_listening if active.port_listening is None else active.port_listening


def _state(service_id: str, active: ActionSeams) -> dict[str, Any]:
    if service_id not in api.LISTENER_ENDPOINTS:
        _managed(service_id, active)
    listening = _listening(active)
    with _state_lock:
        process = _owned.get(service_id)
        if process is not None and process.poll() is not None:
            process = _owned.pop(service_id, None)
        listener = _hosted.get(service_id)
        if listener is not None and not _listener_alive(listener):
            listener = _hosted.pop(service_id, None)
        backend = getattr(listener, "backend", None) if listener is not None else None
        framework_loaded: bool | None = None
        if backend is not None:
            framework_loaded = bool(getattr(backend, "loaded", False))
            owned = framework_loaded
        elif service_id == "koboldcpp":
            endpoint = api.LISTENER_ENDPOINTS["koboldcpp"]
            framework_loaded = bool(endpoint.internal_port and listening(endpoint.internal_port))
            owned = process is not None
        else:
            owned = process is not None or listener is not None
        pid = process.pid if process is not None else os.getpid() if listener is not None and owned else None
    supported = ["start", "stop"]
    if service_id in LOCAL_LISTENERS:
        supported += ["listener-start", "listener-stop"]
        if service_id != "koboldcpp":
            supported += ["load", "unload"]
    elif _external_listener(service_id):
        supported += ["listener-start", "listener-stop"]
    elif service_id in _model_actions(active):
        supported += ["load", "unload"]
    return {"id": service_id, "owned": owned, "pid": pid, "actions": supported, "framework_loaded": framework_loaded}


def snapshot(*, seams: ActionSeams | None = None) -> list[dict[str, Any]]:
    active = _seams(seams)
    return [_state(service_id, active) for service_id in api.LISTENER_ENDPOINTS]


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


def _ensure_practice(seams: ActionSeams | None = None) -> None:
    """Build the hosted speech workspace once, in this process. Selection restarts rebuild it on next use."""
    global _practice_dispatch_server, _practice_handler_class, _practice_runtime, _practice_sessions
    active = _seams(seams)
    controls_fn = speech_workspace.saved_controls if active.saved_controls is None else active.saved_controls
    runtime_cls = PracticeRuntime if active.practice_runtime is None else active.practice_runtime
    handler_fn = make_handler if active.make_handler is None else active.make_handler
    with _state_lock:
        if _practice_handler_class is not None:
            return
        controls = controls_fn()
        runtime = runtime_cls(
            controls,
            language_practice.start_chat,
            execution_context(),
            False,
            language_practice.start_image,
            language_practice.start_comfyui,
            sdcpp_proxy.load_model,
        )
        try:
            handler, sessions = handler_fn(controls.engine, runtime.chat_url(), runtime.speech_url(), controls, runtime)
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
    """Lifecycle snapshot of the hosted workspace plus the default coding profile model it does not own."""
    payload: dict[str, Any] = _practice_runtime.snapshot() if _practice_runtime is not None else {"loaded": False}
    payload["coding_model"] = coding_clients.DEFAULT_CODING_AGENT_MODEL
    return payload


def _practice_hosted() -> bool:
    """Whether the speech workspace handler is hosted in this process."""
    return _practice_handler_class is not None


def practice_handler() -> tuple[type, DispatchServer] | None:
    """The hosted speech workspace handler and its dispatch server, or None when not hosted."""
    if _practice_handler_class is None or _practice_dispatch_server is None:
        return None
    return _practice_handler_class, _practice_dispatch_server


def autostart_practice(*, seams: ActionSeams | None = None) -> None:
    """Build the hosted speech workspace at workbench startup. It is part of the workbench, not a managed service."""
    try:
        _ensure_practice(seams)
    except Exception as error:
        print(f"[FAIL] speech workspace autostart failed: {error}", flush=True)


LOCAL_LISTENERS = ("asr", "audiocpp", "comfyui", "koboldcpp", "llamacpp", "openwebui", "polystrata", "sdcpp")


def autostart_local_listeners(*, seams: ActionSeams | None = None) -> None:
    """Host every local lazy listener at workbench startup. frameworks still start on demand."""
    active = _seams(seams)
    listening = _listening(active)
    started: list[str] = []
    skipped: list[str] = []
    failed = 0
    for service_id in LOCAL_LISTENERS:
        endpoint = api.LISTENER_ENDPOINTS.get(service_id)
        if endpoint is None:
            continue
        try:
            if listening(endpoint.port):
                skipped.append(service_id)
                continue
            if active.start is not None:
                active.start(service_id)
            else:
                _start_local_listener(service_id, active)
            started.append(service_id)
        except Exception as error:
            failed += 1
            print(f"[FAIL] {service_id} listener autostart failed: {error}", flush=True)
    print(
        f"[workbench] Local listeners: {len(started)} started, {len(skipped)} already listening, {failed} failed",
        flush=True,
    )
    api.invalidate_caches()


def _start_local_listener(service_id: str, active: ActionSeams) -> dict[str, Any]:
    endpoint = api.LISTENER_ENDPOINTS[service_id]
    if service_id == "asr":
        _ensure_practice(active)
    listening = launch_util.port_listening if active.port_listening is None else active.port_listening
    with _state_lock:
        listener = _hosted.get(service_id)
        if _listener_alive(listener):
            return _state(service_id, active)
        _hosted.pop(service_id, None)
        ports = (endpoint.port,) if endpoint.internal_port is None else (endpoint.port, endpoint.internal_port)
        busy = next((port for port in ports if listening(port)), None)
        if busy is not None:
            raise RuntimeError(
                f"{service_id} is already listening on port {busy}; "
                "it was not started by the workbench and is left alone"
            )
        if service_id == "asr":
            runtime, handler = _practice_runtime, _practice_handler_class
            if runtime is None or handler is None:
                raise RuntimeError("speech workspace is not available for the ASR listener")
            _hosted[service_id] = local_listeners.start(
                service_id,
                public_port=endpoint.port,
                internal_port=endpoint.internal_port,
                quiet=True,
                handler=handler,
                upstream=asr_selector.backend(runtime.controls.engine).url(),
            )
        else:
            _hosted[service_id] = local_listeners.start(
                service_id, public_port=endpoint.port, internal_port=endpoint.internal_port, quiet=True
            )
    return _state(service_id, active)


def stop_local_listeners() -> None:
    """Close every in-process listener and its framework backend on Workbench shutdown."""
    with _state_lock:
        listeners = list(_hosted.items())
        _hosted.clear()
    for service_id, listener in listeners:
        try:
            listener.stop()
        except Exception as error:
            print(f"[workbench] local listener {service_id} stop failed: {error}", flush=True)


def _hosted_listener(service_id: str, active: ActionSeams) -> HostedListener:
    with _state_lock:
        listener = _hosted.get(service_id)
        if listener is not None and _listener_alive(listener):
            return listener
    _start_local_listener(service_id, active)
    with _state_lock:
        listener = _hosted.get(service_id)
    if listener is None:
        raise RuntimeError(f"{service_id} listener did not start")
    return listener


def _start_kobold_backend(active: ActionSeams) -> dict[str, Any]:
    endpoint = api.LISTENER_ENDPOINTS["koboldcpp"]
    listening = _listening(active)
    with _state_lock:
        process = _owned.get("koboldcpp")
        if process is not None and process.poll() is None:
            return _state("koboldcpp", active)
    if endpoint.internal_port is not None and listening(endpoint.internal_port):
        raise RuntimeError("koboldcpp backend is already listening; it is left alone")
    title, launch = _managed("koboldcpp", active)
    process = launch()
    if process is None:
        raise RuntimeError(f"{title} was reused by its launcher and is not owned by the workbench")
    with _state_lock:
        _owned["koboldcpp"] = process
    waiter = wait_ready if active.wait_ready is None else active.wait_ready
    ready = http_ready if active.http_ready is None else active.http_ready
    try:
        waiter(
            lambda: ready(f"http://127.0.0.1:{endpoint.internal_port}/", strict=True),
            120,
            label=title,
            process=process,
            interval=0.5,
        )
    except BaseException:
        _stop_process("koboldcpp", active)
        raise
    api.invalidate_caches()
    return _state("koboldcpp", active)


def _start(service_id: str, *, seams: ActionSeams | None = None) -> dict[str, Any]:
    active = _seams(seams)
    if service_id in LOCAL_LISTENERS:
        listener = _hosted_listener(service_id, active)
        backend = getattr(listener, "backend", None)
        if backend is not None:
            backend.start_backend()
            api.invalidate_caches()
            return _state(service_id, active)
        if service_id == "koboldcpp":
            return _start_kobold_backend(active)
        return _state(service_id, active)
    title, launch = _managed(service_id, active)
    endpoint = api.LISTENER_ENDPOINTS[service_id]
    listening = launch_util.port_listening if active.port_listening is None else active.port_listening
    waiter = wait_ready if active.wait_ready is None else active.wait_ready
    ready = http_ready if active.http_ready is None else active.http_ready
    with _state_lock:
        process = _owned.get(service_id)
        if process is not None and process.poll() is None:
            return _state(service_id, active)
        ports = [endpoint.port]
        if endpoint.internal_port is not None:
            ports.append(endpoint.internal_port)
        busy = next((port for port in ports if listening(port)), None)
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
        waiter(
            lambda: ready(api.service_endpoint(service_id), strict=True),
            120,
            label=title,
            process=process,
            interval=0.5,
        )
    except BaseException:
        _stop_process(service_id, active)
        raise
    return _state(service_id, active)


def _stop_process(service_id: str, active: ActionSeams) -> None:
    with _state_lock:
        process = _owned.pop(service_id, None)
    if process is not None:
        title, _launch = _managed(service_id, active)
        stop = stop_owned if active.stop_owned is None else active.stop_owned
        stop(process, title=title)


def _unload_quietly(service_id: str, active: ActionSeams) -> None:
    action_map = _model_actions(active)
    actions = action_map.get(service_id)
    if actions is None:
        return
    try:
        actions[1]()
    except Exception as error:
        print(f"[workbench] {service_id} unload before stop failed: {error}")


def _stop(service_id: str, *, seams: ActionSeams | None = None) -> dict[str, Any]:
    active = _seams(seams)
    if service_id in LOCAL_LISTENERS:
        with _state_lock:
            listener = _hosted.get(service_id)
            backend = getattr(listener, "backend", None) if listener is not None else None
        if backend is not None:
            if not getattr(backend, "loaded", False):
                raise RuntimeError(f"{service_id} framework is not running")
            backend.stop_backend()
            api.invalidate_caches()
            return _state(service_id, active)
        if service_id == "koboldcpp":
            with _state_lock:
                process = _owned.get("koboldcpp")
            if process is None or process.poll() is not None:
                raise RuntimeError("koboldcpp framework is not owned by the workbench; it was left running")
            _stop_process("koboldcpp", active)
            api.invalidate_caches()
            return _state("koboldcpp", active)
        with _state_lock:
            listener = _hosted.pop(service_id, None)
        if listener is None or not listener.thread.is_alive():
            raise RuntimeError(f"{service_id} is not owned by the workbench; it was left running")
        listener.stop()
        return _state(service_id, active)
    _managed(service_id, active)
    with _state_lock:
        process = _owned.get(service_id)
        if process is None or process.poll() is not None:
            _owned.pop(service_id, None)
            raise RuntimeError(f"{service_id} is not owned by the workbench; it was left running")
    _unload_quietly(service_id, active)
    _stop_process(service_id, active)
    return _state(service_id, active)


def _speech_stage_route(service_id: str, stage: str, active: ActionSeams, load: bool) -> dict[str, Any]:
    if stage not in speech_stages.STAGES:
        raise ValueError(f"Unknown speech stage: {stage}")
    _ensure_practice(active)
    if _practice_runtime is None:
        raise RuntimeError("speech workspace is still starting")
    mode = "preload" if load else "unloaded"
    speech_stages.change(_practice_runtime, {"stage": stage, "mode": mode}, _practice_sessions)
    return _state(service_id, active)


def _coding_model_route(service_id: str, active: ActionSeams, load: bool, model: str | None) -> dict[str, Any]:
    listener = _hosted_listener(service_id, active)
    backend = getattr(listener, "backend", None)
    if backend is None:
        raise ValueError(f"{service_id} has no model load route")
    if load:
        backend.load_model(model)
    else:
        backend.unload_model()
    api.invalidate_caches()
    return _state(service_id, active)


def _local_model_route(
    service_id: str, active: ActionSeams, load: bool, *, stage: str | None = None, model: str | None = None
) -> dict[str, Any]:
    if stage is not None:
        return _speech_stage_route(service_id, stage, active, load)
    if service_id == "asr":
        return _speech_stage_route(service_id, "asr", active, load)
    if service_id == "koboldcpp":
        raise ValueError("koboldcpp has no model load route")
    return _coding_model_route(service_id, active, load, model)


def _model_route(
    service_id: str,
    active: ActionSeams,
    index: int,
    missing: str,
    *,
    stage: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    if stage is not None:
        return _speech_stage_route(service_id, stage, active, index == 0)
    actions = _model_actions(active).get(service_id)
    if actions is not None:
        actions[index]()
        return _state(service_id, active)
    if service_id in LOCAL_LISTENERS:
        return _local_model_route(service_id, active, index == 0, model=model)
    raise ValueError(f"{service_id} {missing}")


def _require_local_listener(service_id: str) -> None:
    if service_id not in LOCAL_LISTENERS:
        raise ValueError(f"{service_id} has no hosted listener")


def _listener_start(service_id: str, *, seams: ActionSeams | None = None) -> dict[str, Any]:
    active = _seams(seams)
    if _external_listener(service_id):
        return _start(service_id, seams=active)
    _require_local_listener(service_id)
    return _start_local_listener(service_id, active)


def _listener_stop(service_id: str, *, seams: ActionSeams | None = None) -> dict[str, Any]:
    active = _seams(seams)
    if _external_listener(service_id):
        return _stop(service_id, seams=active)
    _require_local_listener(service_id)
    with _state_lock:
        listener = _hosted.pop(service_id, None)
    if listener is None or not listener.thread.is_alive():
        raise RuntimeError(f"{service_id} listener is not running")
    listener.stop()
    return _state(service_id, active)


def start_many(service_ids: list[str], *, seams: ActionSeams | None = None) -> dict[str, Any]:
    """Start several managed services one after another. One failure does not stop the rest."""
    active = _seams(seams)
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
                state = active.start(service_id) if active.start is not None else _start(service_id, seams=active)
                results.append({"id": service_id, "state": state})
            except Exception as error:
                results.append({"id": service_id, "error": str(error)})
        api.invalidate_caches()
        return {"results": results}
    finally:
        _action_lock.release()


def perform(
    service_id: str,
    action: str,
    *,
    seams: ActionSeams | None = None,
    stage: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Run one allowlisted action. A second action while one runs is refused."""
    active = _seams(seams)
    runners: dict[str, Callable[..., dict[str, Any]]] = {
        "start": _start,
        "stop": _stop,
        "listener-start": _listener_start,
        "listener-stop": _listener_stop,
    }
    if action not in (*runners, "load", "unload"):
        raise ValueError(f"Unknown action: {action}")
    if not _action_lock.acquire(blocking=False):
        raise BlockingIOError("Another workbench action is running")
    try:
        print(f"[workbench] {action} {service_id}", flush=True)
        if action in ("load", "unload"):
            index = 0 if action == "load" else 1
            result = _model_route(service_id, active, index, f"has no model {action} route", stage=stage, model=model)
        else:
            result = runners[action](service_id, seams=active)
        api.invalidate_caches()
        return result
    finally:
        _action_lock.release()
