"""Task-owned CPU streaming HTTP adapter over the pinned Parakeet C API."""

import argparse
import json
import os
import threading
from collections.abc import Iterable
from http.server import BaseHTTPRequestHandler
from typing import Any, ClassVar, Protocol
from urllib.parse import parse_qs, urlsplit

from scripts.config import launcher_speech as speech_cfg
from scripts.config.models import api as model_cfg
from scripts.launchers.proxy_util import ExclusiveThreadingHTTPServer, read_request_body, send_bytes
from scripts.launchers.shared.media.audio import decode_audio, mono_resample
from scripts.launchers.shared.transport.http_input import chunks
from scripts.launchers.speech.asr.parakeetcpp.streaming import Model, clean_transcript
from scripts.launchers.speech.asr.shared import requests


class ModelStream(Protocol):
    """The native streaming decoder a request runs over."""

    def push(self, frame: bytes) -> str: ...

    def finish(self) -> str: ...


class _StreamingHandler(BaseHTTPRequestHandler):
    """One active stream at a time. Live requests emit SSE deltas, uploads answer JSON.

    set by serve on the per-run
    subclass
    """

    protocol_version = "HTTP/1.1"
    model: ClassVar[Any]
    lock: ClassVar[Any]

    def do_GET(self) -> None:
        send_bytes(self, 200 if self.path == "/health" else 404, b'{"backend":"cpu","threads":8}', "application/json")

    def do_POST(self) -> None:
        self.connection.settimeout(20)
        self.close_connection = True
        if not self.lock.acquire(blocking=False):
            send_bytes(self, 429, b'{"error":"An ASR stream is active"}', "application/json")
            return
        stream, begun = None, False
        try:
            stream, inputs, live, begun = self._open()
            text = self._pump(stream, inputs, live)
            self._reply(live, text)
        except (ValueError, RuntimeError, OSError) as error:
            self._fail(begun, error)
        finally:
            if stream:
                stream.close()
            self.lock.release()

    def _open(self) -> tuple[Any, Any, bool, bool]:
        """Return (stream, input chunks, live, response_started)."""
        if urlsplit(self.path).path.endswith("/live"):
            stream, inputs = self._open_live()
            return stream, inputs, True, True
        stream, inputs = self._open_upload()
        return stream, inputs, False, False

    def _open_live(self) -> tuple[Any, Any]:
        query = parse_qs(urlsplit(self.path).query)
        if query.get("sample_rate", ["16000"])[0] != "16000":
            raise ValueError("Expected 16 kHz PCM16")
        stream = self.model.stream(query.get("language", ["auto"])[0])
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        return stream, chunks(self)

    def _open_upload(self) -> tuple[Any, Any]:
        if urlsplit(self.path).path != "/v1/audio/transcriptions":
            raise ValueError("Unknown ASR endpoint")
        if not 0 < int(self.headers.get("Content-Length", "0")) <= 4000000:
            raise ValueError("WAV upload limit exceeded")
        request = requests.parse(read_request_body(self), self.headers.get("Content-Type", ""))
        audio, rate = decode_audio(request.audio)
        pcm = (mono_resample(audio, rate).clip(-1, 1) * 32767).astype("<i2").tobytes()
        if not pcm or len(pcm) > 16000 * 2 * 32:
            raise ValueError("ASR audio limit exceeded")
        stream = self.model.stream(request.language)
        return stream, (pcm[offset : offset + 4096] for offset in range(0, len(pcm), 4096))

    def _pump(self, stream: ModelStream, inputs: Iterable[bytes], live: bool) -> str:
        text = ""
        for frame in inputs:
            delta = stream.push(frame)
            text += delta
            if live and delta:
                self.event({"type": "transcript.text.delta", "delta": delta})
        return text + stream.finish()

    def _reply(self, live: bool, text: str) -> None:
        if live:
            self.event({"type": "transcript.text.done", "text": clean_transcript(text), "raw_text": text})
            return
        send_bytes(
            self, 200, json.dumps({"text": clean_transcript(text), "raw_text": text}).encode(), "application/json"
        )

    def _fail(self, begun: bool, error: Exception) -> None:
        if begun:
            self.event({"type": "error", "error": str(error)})
            return
        send_bytes(self, 400, json.dumps({"error": str(error)}).encode(), "application/json")

    def event(self, value: dict[str, Any]) -> None:
        self.wfile.write(b"data: " + json.dumps(value).encode() + b"\n\n")
        self.wfile.flush()


def _serve(port: int) -> None:
    os.environ["PARAKEET_DEVICE"] = "cpu"
    model = Model(
        speech_cfg.PARAKEETCPP_STREAM_LIBRARY,
        model_cfg.path("asr/nemotron-3.5-streaming-q8_0/nemotron-3.5-asr-streaming-0.6b-q8_0.gguf"),
    )
    handler = type("Handler", (_StreamingHandler,), {"model": model, "lock": threading.Lock()})
    try:
        with ExclusiveThreadingHTTPServer(("127.0.0.1", port), handler) as server:
            server.serve_forever()
    finally:
        model.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    _serve(parser.parse_args().port)
