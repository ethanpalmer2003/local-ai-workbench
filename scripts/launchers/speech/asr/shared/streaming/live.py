"""Bounded microphone sessions shared by both practice gateways.

PCM uploads and polling serialize access to Turns. Stop, idle expiry and gateway
shutdown own cleanup. No helper starts until the user starts listening.
"""

import json
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.shared import speech_delivery
from scripts.launchers.proxy_util import read_request_body, same_workspace_origin, send_bytes, send_json_error
from scripts.launchers.speech.asr import selector
from scripts.launchers.speech.asr.shared.languages import capabilities
from scripts.launchers.speech.asr.shared.streaming.segment_stream import SegmentStream
from scripts.launchers.speech.asr.shared.streaming.turns import Turns
from scripts.launchers.speech.asr.shared.streaming.websocket_stream import WebSocketBridge


def _vad_settings(silence_ms: int | None = None):
    """The VAD settings for one session. A client may shorten or lengthen the silence that ends a turn."""
    if silence_ms is None:
        return speech_cfg.AUDIOCPP_VAD
    if not isinstance(silence_ms, int) or not 200 <= silence_ms <= 1500:
        raise ValueError("Silence before send must be 200-1500 ms")
    return replace(speech_cfg.AUDIOCPP_VAD, silence_ms=silence_ms)


class Sessions:
    def __init__(
        self,
        engine: profile_cfg.AsrStartupEngine | None = profile_cfg.AsrStartupEngine.AUDIOCPP,
        *,
        capabilities_provider: Callable[..., Any] | None = None,
        turns_factory: Callable[..., Any] | None = None,
        send_error: Callable[..., Any] | None = None,
    ):
        self.engine = engine
        self._capabilities = capabilities if capabilities_provider is None else capabilities_provider
        self._turns_factory = Turns if turns_factory is None else turns_factory
        self._send_error = send_json_error if send_error is None else send_error
        self.lock = threading.Lock()
        self.turns = None
        self.token = ""
        self.vad_settings = speech_cfg.AUDIOCPP_VAD
        self.touched = 0.0
        self.closed = threading.Event()
        self.reaper = threading.Thread(target=self._expire, daemon=True)
        self.reaper.start()

    def _drop(self):
        turns, self.turns = self.turns, None
        self.token = ""
        if turns:
            turns.close()

    def reset(self, engine):
        with self.lock:
            self._drop()
            self.engine = engine

    def _expire(self):
        while not self.closed.wait(5):
            with self.lock:
                if self.turns and time.monotonic() - self.touched > 30:
                    self._drop()

    def close(self):
        self.closed.set()
        with self.lock:
            self._drop()
        self.reaper.join(timeout=6)

    def _nemo_transport(self, streaming: bool, language: str) -> "WebSocketBridge | None":
        if not (streaming and self.engine == profile_cfg.AsrStartupEngine.NEMO):
            return None
        return WebSocketBridge(
            selector.backend(self.engine).url().replace("http://", "ws://") + "/v1/audio/transcriptions/realtime",
            language,
            project_cfg.component("speech/asr/nemo-speechcpp").logs_dir / f"websocket-{time.time_ns()}.log",
        )

    def _start_session(self, body: bytes) -> dict[str, Any]:
        if self.turns:
            raise ValueError("Already listening; stop the other microphone session first")
        if self.engine is None:
            raise ValueError("Transcription is off for this stack")
        request = json.loads(body)
        if not isinstance(request, dict):
            raise ValueError("Expected a JSON object")
        language = request.get("language", "auto")
        self.vad_settings = _vad_settings(request.get("silence_ms"))

        allowed = self._capabilities(self.engine)["asr"]["ready_languages"]
        if language != "auto" and language not in allowed:
            raise ValueError("Choose a language supported by the selected ASR model")
        folder = project_cfg.component("speech/both/audiocpp").logs_dir
        folder.mkdir(parents=True, exist_ok=True)
        streaming = speech_delivery.asr_plan(self.engine.value)["mode"] == "streaming"
        factory = (
            None
            if streaming
            and self.engine in profile_cfg.AUDIOCPP_ASR_ENGINES + (profile_cfg.AsrStartupEngine.PARAKEET_STREAM,)
            else lambda: SegmentStream(selector.backend(self.engine), language)
        )
        transport = self._nemo_transport(streaming, language)
        if transport is not None:
            factory = transport.stream
        turns = self._turns_factory(
            selector.backend(self.engine).url(),
            folder / f"silero-{time.time_ns()}.log",
            language=language,
            stream_factory=factory,
            transport=transport,
            settings=self.vad_settings,
        )
        try:
            turns.start()
        except Exception:
            turns.close()
            raise
        self.turns, self.token = turns, uuid.uuid4().hex
        self.touched = time.monotonic()
        return {"session": self.token, "sample_rate": 16000, "frame_samples": 512}

    def _push(self, turns: "Turns", body: bytes) -> dict[str, Any]:
        try:
            events = []
            for offset in range(0, len(body), 1024):
                events.extend(turns.push(body[offset : offset + 1024]))
            events.extend(turns.poll())
            return {"events": events}
        except Exception:
            self._drop()
            raise

    def request(self, path: str, body: bytes) -> dict[str, Any]:
        with self.lock:
            if self.closed.is_set():
                raise ValueError("Practice gateway is closing")
            if path == "/asr/live/start":
                return self._start_session(body)
            if not self.turns or path not in (f"/asr/live/{self.token}/audio", f"/asr/live/{self.token}/stop"):
                raise ValueError("Microphone session expired or was stopped")
            self.touched = time.monotonic()
            if path.endswith("/stop"):
                self._drop()
                return {"events": []}
            if len(body) % 1024:
                raise ValueError("Audio must contain complete 512-sample PCM16 frames")
            return self._push(self.turns, body)

    def route(self, handler, method: str, path: str, engine: profile_cfg.AsrStartupEngine | None) -> bool:
        """Browsers must use this gateway's origin. Never let another website start a native helper."""
        if not path.startswith("/asr/live/"):
            return False
        if engine is None:
            self._send_error(handler, 400, "Transcription is off for this stack", "invalid_request_error")
            return True
        if not supported(engine) or method != "POST":
            self._send_error(
                handler, 400, "This recognizer does not have automatic turns; POST is required", "invalid_request_error"
            )
            return True
        if not same_workspace_origin(handler.headers.get("Origin"), handler.headers.get("Host")):
            self._send_error(handler, 403, "Use the practice page on this server", "invalid_request_error")
            return True
        try:
            length = int(handler.headers.get("Content-Length", "0"))
            if not 0 <= length <= 32768:
                raise ValueError("Microphone request exceeds one second of audio")
            result = self.request(path, read_request_body(handler))
            send_bytes(handler, 200, json.dumps(result).encode(), "application/json")
        except (ValueError, TypeError, AttributeError) as error:
            self._send_error(handler, 400, str(error), "invalid_request_error")
        except (RuntimeError, OSError) as error:
            self._send_error(handler, 502, str(error), "backend_response_error")
        return True


def supported(engine: profile_cfg.AsrStartupEngine, values: dict[str, str] | None = None) -> bool:
    return speech_delivery.asr_plan(engine.value, values)["mode"] != "whole"
