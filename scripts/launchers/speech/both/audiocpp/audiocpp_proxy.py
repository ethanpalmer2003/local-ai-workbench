"""AudioCpp TTS proxy: model/voice fallbacks, streaming defaults and Breeze text rules in one transform."""

import argparse
import importlib
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.launch_util import port_listening, prepare_service_port, print_settings, trigger_preload
from scripts.launchers.proxy_lazy import LazyExistingMixin, ProcessLazyBackend
from scripts.launchers.proxy_restart import ProxyRestartController, reload_proxy_configuration
from scripts.launchers.proxy_util import ThreadedServer
from scripts.launchers.runtime.gpu_memory import get_gpu_memory_snapshot, report_vram_usage_async
from scripts.launchers.speech.both.audiocpp import audiocpp, audiocpp_catalog, tts_text_processing
from scripts.launchers.speech.both.audiocpp.tts_proxy import (
    TtsProxyConfig,
    is_streaming_request,
    run_tts_json_proxy,
    start_tts_json_proxy,
)
from scripts.shared.processes import ready_url
from scripts.shared.wait import http_ready, wait_ready

Payload = dict[str, object]


@dataclass(frozen=True)
class TransformHooks:
    """Collaborators a test can inject into one transform without patching module globals."""

    service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None
    clone_voices: tuple[str, ...] | None = None
    configured_models: Callable[[], list[dict[str, object]]] | None = None
    resolve_voice_ref: Callable[..., tuple[str, str] | None] | None = None
    tone_state: tts_text_processing.ToneState | None = None
    vocal_events: tts_text_processing.BreezeVocalEventSettings | None = None
    tones: tts_text_processing.BreezeToneSettings | None = None
    clean_text: Callable[..., tuple[str | None, float]] | None = None


def transform(payload: Payload, *, hooks: TransformHooks | None = None) -> Payload | None:
    """a both-mode model clones only when the client names a clone voice. A preset speaker stays a preset."""
    selected = TransformHooks() if hooks is None else hooks
    service = speech_cfg.AUDIOCPP_SERVICE if selected.service is None else selected.service
    clone_voices = speech_cfg.AUDIOCPP_PROXY_CLONE_VOICES if selected.clone_voices is None else selected.clone_voices
    models = audiocpp_catalog.configured_models if selected.configured_models is None else selected.configured_models
    resolve_reference = (
        audiocpp_catalog.resolve_voice_ref if selected.resolve_voice_ref is None else selected.resolve_voice_ref
    )
    if payload.pop("_comparison", False):
        audiocpp_catalog.validate_comparison(
            payload, models=models(), clone_voices=clone_voices, resolve_reference=resolve_reference
        )
    _apply_stream_defaults(payload, service)
    if is_streaming_request(payload):
        _apply_streaming_options(payload, service)
    model = _apply_model_fallback(payload)
    clone_requested = str(payload.get("voice", "")).strip() in clone_voices
    if audiocpp_catalog.supports_clone(model, models=models()) and (
        clone_requested or not audiocpp_catalog.declares_voice_presets(model)
    ):
        _apply_voice_ref_fallback(payload, clone_voices, resolve_reference)
    else:
        dropped = [key for key in ("voice", "voice_ref", "reference_text") if payload.get(key)]
        for key in dropped:
            payload.pop(key, None)
        if dropped:
            print(f"[WARN] {model}: dropped voice field(s): {', '.join(dropped)}")
    if model in speech_cfg.BREEZE_MODELS:
        tts_text_processing.apply_breeze_tone(payload, tones=selected.tones, state=selected.tone_state)
    if not isinstance(payload.get("input"), str):
        return None
    clean = tts_text_processing.clean_text if selected.clean_text is None else selected.clean_text
    cleaned, _ = clean(payload, vocal_events=selected.vocal_events)
    if cleaned is None:
        return None
    payload["input"] = cleaned
    preset = _preset_for(model)
    if preset and preset.prepend:
        payload["input"] = preset.prepend + cleaned
    _apply_request_options(payload, preset, model)
    return payload


def _apply_stream_defaults(
    payload: Payload, service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None
) -> None:
    """Apply the streaming defaults to one payload.

    - With native streaming enabled, requests use the configured PCM transport unless the client
      explicitly sent stream:false
    - A streamed request always carries response_format=pcm, since audio.cpp accepts no other
      format for streaming. A client-supplied value can never leave it inconsistent.
    """
    active = speech_cfg.AUDIOCPP_SERVICE if service is None else service
    selected = str(payload.get("model") or active.model)
    preset = _preset_for(selected) if selected in speech_cfg.AUDIOCPP_PROXY_ACCEPTED_MODELS else None
    if payload.get("stream") is False and payload.get("stream_format") is not None:
        print(f"[audiocpp-proxy] stream is false; dropped stream_format {payload['stream_format']!r}")
        payload.pop("stream_format", None)
    if preset and not preset.streaming_supported:
        if is_streaming_request(payload):
            raise audiocpp_catalog.ComparisonSelectionError("This model supports Complete WAV only; disable streaming")
        payload["stream"] = False
        payload.setdefault("response_format", "wav")
        return
    if active.streaming_enabled and payload.get("stream") is not False:
        payload["stream"] = True
        payload.setdefault("stream_format", active.streaming.transport.value)
        payload["response_format"] = "pcm"


def _apply_streaming_options(
    payload: Payload, service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None
) -> None:
    """Configured streaming tuning values. None means "use the server default".

    - Client-sent options win.
    """
    options = payload.setdefault("options", {})
    if not isinstance(options, dict):
        return
    active = speech_cfg.AUDIOCPP_SERVICE if service is None else service
    settings = active.streaming
    for key in ("stream_frames_per_event", "stream_lookahead_margin", "stream_chunk_policy"):
        value = getattr(settings, key)
        if value is not None:
            options.setdefault(key, value)


def _preset_for(model: str) -> speech_cfg.AudiocppProxyRequestModelPreset | None:
    return speech_cfg.AUDIOCPP_PROXY_MODEL_PRESETS.get(speech_cfg.AudiocppModel(model))


def _apply_model_fallback(payload: Payload) -> str:
    """Fall back to the default model if missing or not one audio.cpp knows about.

    - audio.cpp hard-errors on a missing/unknown model, it does NOT default
      this itself.
    """
    model = str(payload.get("model", ""))
    if model not in speech_cfg.AUDIOCPP_PROXY_ACCEPTED_MODELS:
        requested = model
        model = str(speech_cfg.AUDIOCPP_SERVICE.model)
        print(f"[audiocpp-proxy] model {requested!r} not accepted; using {model!r}")
        payload["model"] = model
    return model


def _apply_voice_ref_fallback(
    payload: Payload, clone_voices: tuple[str, ...], resolve_voice_ref: Callable[..., tuple[str, str] | None]
) -> None:
    """Resolve the request voice to a reference, or use the configured default.

    - The voice name must match a clone voice exactly, so use one name everywhere
    - Unknown names fall back to the default, annotated in the request log line.
    surfaced in the request log line
    with no local voice references at all, the model's own voice is the intended default
    """
    default_voice = speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value
    requested = str(payload.get("voice", "")).strip()
    voice = requested if requested in clone_voices else default_voice
    if requested and voice != requested:
        payload["_voice_fallback"] = requested

    candidates = [voice] if voice == default_voice else [voice, default_voice]
    variant = str(payload.pop("reference_variant", "") or "").strip() or None
    for name in candidates:
        if ref := resolve_voice_ref(name, variant):
            payload["voice"] = name
            payload["voice_ref"], payload["reference_text"] = ref
            return

    payload["voice"] = default_voice
    dropped = [key for key in ("voice_ref", "reference_text") if payload.get(key)]
    for key in dropped:
        payload.pop(key, None)
    if dropped:
        print(f"[audiocpp-proxy] warning: no clone reference resolved {candidates}; dropped {', '.join(dropped)}")
    if clone_voices:
        print(f"[audiocpp-proxy] warning: no clone files found for {candidates}")


@dataclass(frozen=True)
class RequestOptionSources:
    accepted: Callable[[str], frozenset[str]] | None = None
    server_defaults: Callable[[str], dict[str, object]] | None = None
    declares_presets: Callable[[str], bool] | None = None
    default_voice: Callable[[str], str] | None = None


def _apply_request_options(
    payload: Payload,
    preset: speech_cfg.AudiocppProxyRequestModelPreset | None,
    model: str,
    *,
    sources: RequestOptionSources | None = None,
) -> None:
    """the packaged spec is the authority: a client option the model does not declare fails the whole.

      request upstream, so it is dropped here with one line naming what went (Breeze has no `language`).
    a model with named voices speaks its own default. Only a reference-driven model takes `voice`
    """
    active = RequestOptionSources() if sources is None else sources
    accepted_for = audiocpp_catalog.accepted_request_options if active.accepted is None else active.accepted
    server_defaults = (
        audiocpp_catalog.server_request_defaults if active.server_defaults is None else active.server_defaults
    )
    declares_presets = (
        audiocpp_catalog.declares_voice_presets if active.declares_presets is None else active.declares_presets
    )
    default_voice_for = audiocpp_catalog.default_voice_for if active.default_voice is None else active.default_voice
    options = payload.setdefault("options", {})
    if not isinstance(options, dict):
        print(f"[WARN] {model}: request options are not an object; ignored: {options!r}")
        return
    accepted = accepted_for(model)
    dropped = sorted(key for key in options if accepted and key not in accepted)
    if dropped:
        for key in dropped:
            options.pop(key, None)
        print(f"[WARN] {model}: dropped unsupported request option(s): {', '.join(dropped)}", flush=True)
    streaming_keys = {"stream_frames_per_event", "stream_lookahead_margin", "stream_chunk_policy"}
    for key, value in server_defaults(model).items():
        if key in streaming_keys and not is_streaming_request(payload):
            continue
        options.setdefault(key, value)
    for k, v in (preset.request_options if preset else {}).items():
        options.setdefault(k, v)
    if declares_presets(model):
        default_voice = default_voice_for(model)
        if default_voice:
            options.setdefault("voice_id", default_voice)


def trigger_audiocpp_preload(on_success: Callable[[], None] | None = None) -> None:
    """Warm the exact clone path rather than an unconditioned request.

    Breeze can retain the first reference context it sees in its model session.
    """
    default_voice = speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value
    payload: Payload = {"input": "hello", "model": str(speech_cfg.AUDIOCPP_SERVICE.model), "voice": default_voice}
    if ref := audiocpp_catalog.resolve_voice_ref(default_voice):
        payload["voice_ref"], payload["reference_text"] = ref

    trigger_preload(
        enabled=speech_cfg.AUDIOCPP_SERVICE.warmup,
        tag="audiocpp-proxy",
        url=f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.port}/v1/audio/speech",
        payload=payload,
        on_success=on_success,
        ready_url=ready_url("audiocpp", speech_cfg.AUDIOCPP_SERVICE.internal_port),
    )


def _log_settings() -> None:
    """
    - Startup banner: every proxy-relevant settings group, on or off.
    """
    tag = "audiocpp-proxy"
    print_settings(
        tag,
        "vocal events",
        tts_text_processing.BREEZE_VOCAL_EVENTS,
        off=not tts_text_processing.BREEZE_VOCAL_EVENTS.enabled,
    )
    print_settings(
        tag,
        "tones",
        tts_text_processing.BREEZE_TONES,
        off=not (tts_text_processing.BREEZE_TONES.tags_enabled or tts_text_processing.BREEZE_TONES.default_enabled),
    )
    print_settings(tag, "cleanup", speech_cfg.SHARED_TTS_TEXT_CLEANUP)
    model = str(speech_cfg.AUDIOCPP_SERVICE.model)
    if preset := _preset_for(model):
        print_settings(tag, f"preset[{model}]", preset)


def _service_for(
    public_port: int | None, internal_port: int | None
) -> speech_cfg.AudiocppStartupRequestServiceSettings:
    service = speech_cfg.AUDIOCPP_SERVICE
    return replace(
        service,
        port=service.port if public_port is None else public_port,
        internal_port=service.internal_port if internal_port is None else internal_port,
    )


def _models_payload() -> dict[str, Any]:
    models = audiocpp_catalog.configured_models()
    return {"object": "list", "data": [{"id": str(row["id"]), "object": "model"} for row in models]}


def _backend_for(
    service: speech_cfg.AudiocppStartupRequestServiceSettings,
    forwarded: list[str],
    launch_backend: Callable[..., Any],
    gpu_snapshot: Callable[[], Any],
) -> ProcessLazyBackend:
    def start() -> subprocess.Popen[Any]:
        if port_listening(service.internal_port):
            raise RuntimeError(f"AudioCpp port {service.internal_port} is already occupied")
        before = gpu_snapshot()
        process = launch_backend(port=service.internal_port, extra_args=forwarded, report_vram=False)
        wait_ready(
            lambda: http_ready(ready_url("audiocpp", service.internal_port), strict=True),
            120,
            label="AudioCpp",
            process=process,
            interval=0.5,
        )
        if getattr(process, "pid", None):
            report_vram_usage_async("audio.cpp", process.pid, before)
        return process

    return ProcessLazyBackend(
        service.internal_port,
        base_cfg.LLAMACPP_SERVICE.idle_timeout_s,
        tag="audiocpp-proxy",
        name="AudioCpp",
        start=start,
        models=_models_payload,
        extra=lambda: {"model": str(service.model)},
    )


def _controller_for(
    service: speech_cfg.AudiocppStartupRequestServiceSettings, backend: ProcessLazyBackend
) -> ProxyRestartController:
    source = Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"])

    def reload_settings() -> None:
        reload_proxy_configuration(service, "AUDIOCPP_SERVICE")
        importlib.reload(tts_text_processing)

    files = {
        "backend": [source, Path(base_cfg.__file__), Path(speech_cfg.__file__)],
        "proxy": [Path(base_cfg.__file__), Path(speech_cfg.__file__), Path(tts_text_processing.__file__)],
    }
    return ProxyRestartController({"backend": backend.restart, "proxy": reload_settings}, files)


def start_listener(
    *,
    public_port: int | None = None,
    internal_port: int | None = None,
    gpu_snapshot: Callable[[], Any] | None = None,
    extra_args: list[str] | None = None,
    launch_backend: Callable[..., Any] | None = None,
    quiet: bool = False,
) -> ThreadedServer:
    """Host the lazy AudioCpp proxy in the caller's process. the backend starts on POST."""
    service = _service_for(public_port, internal_port)
    forwarded = list(sys.argv[1:] if extra_args is None else extra_args)
    backend = _backend_for(
        service,
        forwarded,
        audiocpp.launch if launch_backend is None else launch_backend,
        get_gpu_memory_snapshot if gpu_snapshot is None else gpu_snapshot,
    )
    config = TtsProxyConfig(
        transform=transform,
        restart_controller=_controller_for(service, backend),
        lazy_backend=backend,
        handler_mixin=LazyExistingMixin,
    )
    return start_tts_json_proxy(
        service, f"http://127.0.0.1:{service.internal_port}", config, on_stop=backend.close, quiet=quiet
    )


def _launch_proxy(
    extra_args: list[str] | None = None,
    *,
    prepare_port: Callable[[int, str], None] | None = None,
    launch_backend: Callable[..., Any] | None = None,
    gpu_snapshot: Callable[[], Any] | None = None,
    run_proxy: Callable[..., None] | None = None,
) -> None:
    forwarded = list(sys.argv[1:] if extra_args is None else extra_args)
    prepare = prepare_service_port if prepare_port is None else prepare_port
    serve = run_tts_json_proxy if run_proxy is None else run_proxy
    service = speech_cfg.AUDIOCPP_SERVICE
    prepare(service.port, "AudioCpp Proxy")
    _log_settings()
    print(f"[audiocpp-proxy] native audio streaming: {service.streaming_enabled}")
    backend = _backend_for(
        service,
        forwarded,
        audiocpp.launch if launch_backend is None else launch_backend,
        get_gpu_memory_snapshot if gpu_snapshot is None else gpu_snapshot,
    )
    serve(
        service,
        f"http://127.0.0.1:{service.internal_port}",
        transform=transform,
        tag="audiocpp-proxy",
        restart_controller=_controller_for(service, backend),
        lazy_backend=backend,
    )


def main(argv: list[str] | None = None) -> None:
    """options this wrapper does not own still belong to the AudioCpp server, so forward them."""
    _, forwarded = argparse.ArgumentParser(description=__doc__).parse_known_args(argv)
    _launch_proxy(extra_args=forwarded)


if __name__ == "__main__":
    main()
