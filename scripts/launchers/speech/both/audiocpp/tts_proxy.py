"""TTS HTTP relay: shared text preparation, streamed audio or complete response bytes.

Synthesis of a long reply can outlast a normal request.
The bound is an idle wait, not total time
"""

import contextlib
import json
import time
import traceback
import uuid
import wave
from collections.abc import Callable
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from io import BytesIO
from threading import Lock
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.proxy_lazy import LazyExistingMixin
from scripts.launchers.proxy_restart import ProxyRestartController
from scripts.launchers.proxy_util import (
    ProxyHandlerMixin,
    ProxyRoute,
    RequestScope,
    ServerFactory,
    ThreadedServer,
    build_forward_headers,
    forward_upstream_error,
    read_request_body,
    relay_stream,
    send_bytes,
    send_json_error,
    send_relayed_body,
    serve_proxy,
    start_proxy,
    streamed_speech_response_headers,
)
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog
from scripts.launchers.workbench import speech_assets
from scripts.shared.http_server import QuietLog

Payload = dict[str, object]

UPSTREAM_TIMEOUT = 300


@dataclass(frozen=True)
class TtsProxyConfig:
    """One TTS proxy handler's relay, transform and lazy backend options."""

    transform: Callable[[Payload], Payload | None] | None = None
    tag: str = "audiocpp-proxy"
    restart_controller: ProxyRestartController | None = None
    request_scope: RequestScope | None = None
    runtime_defaults: Callable[..., dict[str, object]] | None = None
    comparison_catalog: Callable[..., object] | None = None
    read_body: Callable[..., bytes] | None = None
    lazy_backend: object | None = None
    handler_mixin: type | None = None


def test_asset(path: str) -> tuple[bytes, str] | None:
    return speech_assets.read(path)


def is_streaming_request(payload: Payload) -> bool:
    """Whether one request wants streamed audio.

    - Single definition of "this request wants streamed audio", shared with the
      proxy's transform so the two cannot drift apart.
    """
    return payload.get("stream") is True or payload.get("stream_format") in ("audio", "sse")


def _single_line(text: str | None) -> str:
    """
    - Log-friendly single-line form (full text, never truncated).
    """
    return (text or "").replace("\n", " ").strip()


def _log_tts_request(
    tag: str, rid: str, raw_input: str | None, payload: Payload, fallback_from: str | None = None
) -> None:
    instruction = payload.get("instruction")
    voice = payload.get("voice")
    clone_ref = bool(payload.get("voice_ref"))
    transcript_chars = len(str(payload.get("reference_text", "")))
    print(f"[{tag}] [{rid}] Request:")
    print(f"  [INFO] -> Raw Input: {ascii(_single_line(raw_input))}")
    print(
        "  -> Model: "
        f"{payload.get('model')} | Voice: {voice} (clone={clone_ref}, "
        f"transcript_chars={transcript_chars})"
        + (f" (fallback from {fallback_from!r})" if fallback_from else "")
        + (f" | Instruction: {instruction!r}" if instruction is not None else "")
    )


def _fmt_seconds(v: float) -> str:
    """Seconds with up to 2 decimals, trailing zeros trimmed.

    - absolute 0 -> "0s" - tiny value -> "0.03s" (never rounds into a fake "0s")."""
    return f"{v:.2f}".rstrip("0").rstrip(".") + "s"


def _log_tts_response(
    tag: str,
    rid: str,
    spoken_text: str | None,
    generation_time: float,
    transfer: float,
    audio_duration: float,
    total: float,
    transform_ms: float,
    instruction: str | None = None,
    guidance_scale: float | None = None,
) -> None:
    print(f"[{tag}] [{rid}] Response:")
    spoken = f"  -> Spoken: {ascii(_single_line(spoken_text))}"
    if instruction:
        spoken += f" (instruction: {instruction}"
        if guidance_scale is not None:
            spoken += f" gs: {guidance_scale:g}"
        spoken += ")"
    print(spoken)
    line = (
        f"  -> Timing: total={_fmt_seconds(total)} gen={_fmt_seconds(generation_time)}"
        f" transform={_fmt_seconds(transform_ms / 1000)} dur={_fmt_seconds(audio_duration)}"
        + f" transfer={_fmt_seconds(transfer)}"
    )
    print(line)


def _log_tts_skip(tag: str, rid: str, raw_input: str | None) -> None:
    print(f"[{tag}] [{rid}] Skip: {ascii(_single_line(raw_input))}")


def _log_tts_error(tag: str, rid: str, raw_input: str | None, error: Exception) -> None:
    print(f'[{tag}] [{rid}] Error: "{_single_line(raw_input)}" {error}')


def _log_stream_stats(tag: str, rid: str, stats: dict[str, float], model: str | None = None) -> None:
    """rtf = generation time after first audio / audio duration. Under 1.0 means faster than real time.

    - dur assumes 16-bit mono PCM at the configured rate.
    """
    rate = audiocpp_catalog.streaming_defaults(speech_cfg.AUDIOCPP_SERVICE, model)["pcm_sample_rate"]
    line = f"[{tag}] [{rid}] Stream: ttfb={_fmt_seconds(stats['ttfb'])} total={_fmt_seconds(stats['total'])}"
    dur = stats["audio_bytes"] / (rate * 2) if isinstance(rate, (int, float)) and rate > 0 else 0.0
    if dur > 0:
        gen = stats["total"] - stats["ttfb"]
        line += f" dur={_fmt_seconds(dur)} rtf={gen / dur:.2f}"
    if stats["disconnected"]:
        line += " (client disconnected)"
    print(line)


def _request_options(payload: Payload) -> tuple[str | None, float | None]:
    """
    - (instruction, guidance_scale) from payload["options"], for the response log.
    """
    options = payload.get("options")
    if not isinstance(options, dict):
        return None, None
    return options.get("instruction"), options.get("guidance_scale")


@dataclass
class _Prepared:
    payload: Payload
    body: bytes
    fallback: object
    transform_ms: float
    raw_input: str | None


def _wav_duration(data: bytes) -> float:
    """Seconds of audio in a WAV body, or zero when the body is not one. This is telemetry, not the reply.

    a truncated or mislabelled body still goes to the
    client. Only the duration is unknown
    """
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return 0.0
    try:
        with wave.open(BytesIO(data), "rb") as audio:
            return audio.getnframes() / audio.getframerate()
    except (wave.Error, EOFError, OSError):
        return 0.0


class _TtsProxyHandler(QuietLog, ProxyHandlerMixin):
    """--- Request handling ---."""

    upstream_url = ""
    tag = "audiocpp-proxy"
    audio_service = None
    transform = None
    transform_lock = Lock()
    protocol_version = "HTTP/1.1"
    runtime_defaults: ClassVar[Callable[..., dict[str, object]] | None] = None
    comparison_catalog: ClassVar[Callable[..., object] | None] = None
    read_body: ClassVar[Callable[..., bytes] | None] = None

    def _read_body(self) -> bytes:
        read = self.read_body
        return read_request_body(self) if read is None else read(self)

    def _call_upstream(self, method: str, body: bytes):
        """POST/GET to the upstream server.

        - Returns (resp, resp_body, total_time, ttfb)
        - ttfb is time-to-first-byte, i.e. how long the server spent before
          it started responding (generation/model load) versus how long the
          audio transfer took.
        """
        upstream_start = time.perf_counter()
        response = requests.request(
            method,
            self.upstream_url + self.path,
            data=body if body else None,
            headers=build_forward_headers(self.headers, body),
            timeout=UPSTREAM_TIMEOUT,
        )
        ttfb = time.perf_counter() - upstream_start
        response.raise_for_status()
        return response, response.content, time.perf_counter() - upstream_start, ttfb

    def _send_audio(self, response: requests.Response, resp_body: bytes):
        send_relayed_body(self, response, resp_body)
        self.wfile.flush()

    def _forward(self, method: str):
        if method == "GET":
            self._forward_get(method)
            return

        if urlsplit(self.path).path != "/v1/audio/speech":
            self._forward_stream(method)
            return

        rid = uuid.uuid4().hex[:6]
        raw_input = None
        request_start = time.perf_counter()
        try:
            prepared = self._prepare(rid)
            if prepared is None:
                return
            raw_input = prepared.raw_input
            fallback = prepared.fallback
            _log_tts_request(
                self.tag,
                rid,
                raw_input,
                prepared.payload,
                fallback_from=str(fallback) if fallback is not None else None,
            )
            if is_streaming_request(prepared.payload):
                self._stream(method, prepared, rid)
            else:
                self._complete(method, prepared, rid, request_start)
        except audiocpp_catalog.ComparisonSelectionError as error:
            send_json_error(self, 400, str(error), "invalid_comparison_selection")
        except (json.JSONDecodeError, UnicodeDecodeError):
            send_json_error(self, 400, "invalid JSON", "invalid_request")
        except requests.RequestException as e:
            _log_tts_error(self.tag, rid, raw_input, e)
            forward_upstream_error(self, self.tag, e)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            with contextlib.suppress(Exception):
                send_json_error(self, 500, "proxy error", "proxy_error")

    def _forward_stream(self, method: str) -> None:
        """Relay a request that is not speech. An upstream failure is JSON only before headers go out."""
        body = self._read_body()
        try:
            relay_stream(
                self, method, self.upstream_url + self.path, build_forward_headers(self.headers, body), body, self.tag
            )
        except requests.RequestException as error:
            if getattr(self, "_headers_buffer", None):
                forward_upstream_error(self, self.tag, error)
            else:
                _log_tts_error(self.tag, "-", None, error)
                self.close_connection = True

    def _forward_get(self, method: str):
        """the standalone test page belongs to this origin too, so it is served here as well."""
        asset = test_asset(urlsplit(self.path).path)
        if asset is not None:
            send_bytes(self, 200, asset[0], asset[1])
            return
        if self.path == "/proxy/comparison-catalog" and self.audio_service is not None:
            catalog = self.comparison_catalog
            body = json.dumps((audiocpp_catalog.comparison_catalog if catalog is None else catalog)()).encode("utf-8")
            send_bytes(self, 200, body, "application/json")
            return
        if urlsplit(self.path).path == "/proxy/config" and self.audio_service is not None:
            model = parse_qs(urlsplit(self.path).query).get("model", [None])[0]
            defaults = self.runtime_defaults
            payload = (audiocpp_catalog.runtime_defaults if defaults is None else defaults)(self.audio_service, model)
            body = json.dumps(payload).encode("utf-8")
            send_bytes(self, 200, body, "application/json")
            return
        try:
            try:
                response, body, _, _ = self._call_upstream(method, self._read_body())
                self._send_audio(response, body)
            except requests.RequestException as error:
                forward_upstream_error(self, self.tag, error)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            print(f"[{self.tag}] client disconnected mid-response")

    def _prepare(self, rid: str) -> _Prepared | None:
        """Read and self.transform the request while holding the self.transform turn.

        - Returns None when the self.transform skipped the request (204 already sent).
        """
        with self.transform_lock:
            body = self._read_body()
            transform_start = time.perf_counter()
            payload: Payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object")
            raw = payload.get("input")
            raw_input = raw if isinstance(raw, str) else None
            fallback = None
            if self.transform:
                result = self.transform(payload)
                if result is None:
                    send_bytes(self, 204, b"")
                    _log_tts_skip(self.tag, rid, raw_input)
                    return None
                payload = result
                fallback = payload.pop("_voice_fallback", None)
                body = json.dumps(payload).encode("utf-8")
            transform_ms = (time.perf_counter() - transform_start) * 1000 if self.transform else 0.0
        return _Prepared(payload, body, fallback, transform_ms, raw_input)

    def _stream(self, method: str, prepared: _Prepared, rid: str):
        """Once headers are sent, errors must close the stream, not append JSON."""
        try:
            stats = relay_stream(
                self,
                method,
                self.upstream_url + self.path,
                build_forward_headers(self.headers, prepared.body),
                prepared.body,
                self.tag,
                response_headers=streamed_speech_response_headers(prepared.payload),
            )
            if stats:
                _log_stream_stats(self.tag, rid, stats, str(prepared.payload.get("model") or "") or None)
        except Exception:
            traceback.print_exc()
        finally:
            self.close_connection = True

    def _complete(self, method: str, prepared: _Prepared, rid: str, request_start: float):
        payload = prepared.payload
        resp, resp_body, generation_time, ttfb = self._call_upstream(method, prepared.body)
        audio_duration = _wav_duration(resp_body)
        self._send_audio(resp, resp_body)
        total = time.perf_counter() - request_start
        spoken = payload.get("input")
        instruction, guidance_scale = _request_options(payload)
        _log_tts_response(
            self.tag,
            rid,
            spoken if isinstance(spoken, str) else None,
            generation_time,
            generation_time - ttfb,
            audio_duration,
            total,
            transform_ms=prepared.transform_ms,
            instruction=instruction,
            guidance_scale=guidance_scale,
        )


def tts_proxy_handler(
    service: base_cfg.GenericStartupServiceSettings, upstream_url: str, config: TtsProxyConfig | None = None
) -> type[_TtsProxyHandler]:
    """Build one TTS proxy handler class with optional lazy backend ownership."""
    options = TtsProxyConfig() if config is None else config
    audio_service = service if isinstance(service, speech_cfg.AudiocppStartupRequestServiceSettings) else None
    attributes: dict[str, object] = {
        "upstream_url": upstream_url,
        "tag": options.tag,
        "audio_service": audio_service,
        "transform_lock": Lock(),
        "restart_controller": options.restart_controller,
        "request_scope": options.request_scope,
    }
    if options.transform is not None:
        attributes["transform"] = staticmethod(options.transform)
    if options.runtime_defaults is not None:
        attributes["runtime_defaults"] = staticmethod(options.runtime_defaults)
    if options.comparison_catalog is not None:
        attributes["comparison_catalog"] = staticmethod(options.comparison_catalog)
    if options.read_body is not None:
        attributes["read_body"] = staticmethod(options.read_body)
    if options.lazy_backend is None or options.handler_mixin is None:
        return type("TTSProxyHandler", (_TtsProxyHandler,), attributes)
    attributes["backend"] = options.lazy_backend
    return type("TTSProxyHandler", (options.handler_mixin, _TtsProxyHandler), attributes)


def start_tts_json_proxy(
    service: base_cfg.GenericStartupServiceSettings,
    upstream_url: str,
    config: TtsProxyConfig,
    *,
    on_server: Callable[[ThreadingHTTPServer], None] | None = None,
    on_stop: Callable[[], None] | None = None,
    server_factory: ServerFactory | None = None,
    quiet: bool = False,
) -> ThreadedServer:
    """Host one AudioCpp TTS proxy in a daemon thread instead of blocking."""
    handler = tts_proxy_handler(service, upstream_url, config)
    if not quiet:
        print(f"[{config.tag}] service: {service}")
    return start_proxy(
        ProxyRoute(handler, service.listen_ip, service.port, upstream_url, config.tag, on_server),
        on_stop=on_stop,
        server_factory=server_factory,
        quiet=quiet,
    )


def run_tts_json_proxy(
    service: base_cfg.GenericStartupServiceSettings,
    upstream_url: str,
    transform: Callable[[Payload], Payload | None] | None = None,
    tag: str = "audiocpp-proxy",
    restart_controller: ProxyRestartController | None = None,
    request_scope: RequestScope | None = None,
    on_server: Callable[[ThreadingHTTPServer], None] | None = None,
    *,
    runtime_defaults: Callable[..., dict[str, object]] | None = None,
    comparison_catalog: Callable[..., object] | None = None,
    read_body: Callable[..., bytes] | None = None,
    lazy_backend: object | None = None,
    serve: Callable[..., None] | None = None,
):
    """Relay TTS requests. Serialize stateful text preparation, leaving playback to clients.

    a plain function attribute would bind as a
    method and receive self
    """
    config = TtsProxyConfig(
        transform=transform,
        tag=tag,
        restart_controller=restart_controller,
        request_scope=request_scope,
        runtime_defaults=runtime_defaults,
        comparison_catalog=comparison_catalog,
        read_body=read_body,
        lazy_backend=lazy_backend,
        handler_mixin=LazyExistingMixin if lazy_backend is not None else None,
    )
    handler = tts_proxy_handler(service, upstream_url, config)
    print(f"[{tag}] service: {service}")
    serve_fn = serve_proxy if serve is None else serve
    serve_fn(handler, service.listen_ip, service.port, upstream_url, tag, on_server)
