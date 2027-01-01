"""Shared ASR HTTP routes, usable without either chat runtime."""

import json
import os
from collections.abc import Callable
from dataclasses import replace
from http.server import BaseHTTPRequestHandler
from typing import Any
from urllib.parse import parse_qs, urlsplit

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import speaker_profiles
from scripts.config.shared import speech_views
from scripts.launchers.proxy_util import build_forward_headers, forward_upstream_error, send_bytes, send_json_error
from scripts.launchers.speech.asr import selector
from scripts.launchers.speech.asr.shared import languages, practice_models
from scripts.launchers.speech.asr.shared.delivery import tts_plan
from scripts.launchers.speech.asr.shared.streaming import live
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog, tts_proxy


def transcribe(
    handler,
    body: bytes,
    engine: profile_cfg.AsrStartupEngine,
    *,
    backend: Any | None = None,
    sender: Callable[..., None] | None = None,
) -> None:
    send = send_bytes if sender is None else sender
    selected = selector.backend(engine) if backend is None else backend
    try:
        data, content_type = selected.transcribe(
            body, handler.headers.get("Content-Type", ""), build_forward_headers(handler.headers, body)
        )
        send(handler, 200, data, content_type)
    except (ValueError, TypeError) as error:
        send_json_error(handler, 400, str(error), "invalid_request_error")
    except requests.RequestException as error:
        forward_upstream_error(handler, "asr", error)
    except TimeoutError:
        send_json_error(handler, 504, "ASR request timed out", "backend_timeout")
    except RuntimeError as error:
        send_json_error(handler, 502, str(error), "backend_response_error")


def static_get(
    handler: BaseHTTPRequestHandler,
    path: str,
    engine: profile_cfg.AsrStartupEngine | None,
    chat_runtime: str,
    on_demand: bool = False,
    llm_model: str | None = None,
    chat_ui_url: str | None = None,
    delivery_plan: dict[str, Any] | None = None,
    *,
    sender: Callable[..., None] | None = None,
    speaker_rows: Callable[[], list[dict[str, object]]] | None = None,
    speaker_default: Callable[[], str] | None = None,
    tts_models: Callable[[], list[dict[str, Any]]] | None = None,
    capability_provider: Callable[..., dict[str, Any]] | None = None,
) -> bool:
    send = send_bytes if sender is None else sender
    rows = speaker_profiles.profiles if speaker_rows is None else speaker_rows
    default_speaker = speaker_profiles.default_speaker if speaker_default is None else speaker_default
    tts_rows = practice_models.tts_models if tts_models is None else tts_models
    capabilities = languages.capabilities if capability_provider is None else capability_provider
    if (asset := tts_proxy.test_asset(path)) is not None:
        send(handler, 200, asset[0], asset[1])
        return True
    if path == "/proxy/config":
        model = parse_qs(urlsplit(handler.path).query).get("model", [None])[0]
        send(handler, 200, json.dumps(_workspace_defaults(model)).encode(), "application/json")
        return True
    if path == "/proxy/comparison-catalog":
        send(handler, 200, json.dumps(audiocpp_catalog.comparison_catalog()).encode(), "application/json")
        return True
    if path == "/asr/status":
        chat_port = (
            speech_cfg.GEMMA_AUDIO_ASR.port
            if engine == profile_cfg.AsrStartupEngine.GEMMA_AUDIO
            else speech_cfg.LLAMACPP_PRACTICE.internal_port
        )
        status: dict[str, object] = {
            "engine": engine.value if engine is not None else "off",
            "ready": False,
            "chat_runtime": chat_runtime,
            "test_url": speech_views.page("test").route,
            "on_demand": on_demand,
            "llm_model": llm_model or (speech_cfg.GEMMA_AUDIO_ASR.model.name if on_demand else None),
            "chat_ui_url": chat_ui_url or f"http://127.0.0.1:{chat_port}/",
            "automatic_turns": False,
            "delivery": delivery_plan,
            "workspace_pid": os.getpid() if on_demand else None,
            "stages": {
                "image": {"runtime": "sd.cpp", "model": base_cfg.SDCPP_SERVICE.model},
                "videogen": {"runtime": "ComfyUI", "model": profile_cfg.default_videogen_model()},
            },
            "speakers": rows(),
            "default_speaker": default_speaker(),
            "languages": {},
        }
        if engine is not None:
            query = parse_qs(urlsplit(handler.path).query)
            tts_id = (query.get("tts") or [None])[0]
            llm_id = (query.get("llm") or [None])[0]
            if tts_id not in {row["id"] for row in tts_rows()}:
                tts_id = None
            capability_map = (
                capabilities(engine, tts_id=tts_id, llm_id=llm_id)
                if tts_id is not None or llm_id is not None
                else capabilities(engine)
            )
            status.update(
                ready=on_demand or (selector.backend(engine).ready() if selector.external(engine) else True),
                automatic_turns=live.supported(engine),
                languages=capability_map,
            )
        send(handler, 200, json.dumps(status).encode(), "application/json")
        return True
    return False


def _workspace_defaults(
    model: str | None = None,
    *,
    spec_provider: Callable[[], dict[str, Any]] | None = None,
    defaults_provider: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, object]:
    """Expose selected weights and the common delivery policy. A named model answers with its own.

    the practice model answers with its own configured spec.
    Another model answers with its config entry
    """

    spec_fn = practice_models.tts_spec if spec_provider is None else spec_provider
    defaults_fn = audiocpp_catalog.runtime_defaults if defaults_provider is None else defaults_provider
    spec = spec_fn()
    plan = tts_plan(spec=spec)
    voice = speech_cfg.TTS_FAMILY_DEFAULT_VOICE.get(str(spec["family"]), speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value)
    selected = model or spec["id"]
    service = replace(speech_cfg.AUDIOCPP_SERVICE, model=selected, voice=voice)
    result = defaults_fn(service, specs=[spec]) if selected == spec["id"] else defaults_fn(service, model=selected)
    result.update(
        practice_gateway=True,
        practice_url=speech_views.page("practice").route.rstrip("/"),
        practice_model=profile_cfg.LANGUAGE_PRACTICE.tts_model,
        models=audiocpp_catalog.configured_models(),
        streaming_enabled=plan["mode"] == "streaming",
        streaming_supported="streaming" in plan["supported"],
        delivery=plan,
        playback_note="",
    )
    return result
