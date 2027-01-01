"""ASR API gateway with optional llama.cpp chat forwarding."""

import argparse
import json
import threading
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from typing import Any, ClassVar
from urllib.parse import urlsplit

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.shared import speech_views
from scripts.launchers import launch_util
from scripts.launchers.llamacpp import speech_ui
from scripts.launchers.proxy_util import (
    ProxyHandlerMixin,
    build_forward_headers,
    read_request_body,
    relay_stream,
    same_workspace_origin,
    send_bytes,
    send_json_error,
    serve_proxy,
    streamed_speech_response_headers,
)
from scripts.launchers.speech.asr import selector
from scripts.launchers.speech.asr.shared import comfyui_generation, delivery, http_api, lifecycle_http, practice_models
from scripts.launchers.speech.asr.shared.practice_selection import Selection
from scripts.launchers.speech.asr.shared.streaming import live


@dataclass(frozen=True)
class ProxySeams:
    """Optional request-body and relay collaborators for one proxy handler."""

    read_body: Callable[..., bytes] | None = None
    relay: Callable[..., Any] | None = None


class _AsrProxyHandler(ProxyHandlerMixin):
    """set by run_proxy on the per-run subclass.

    ProxyHandlerMixin covers _dispatch. Overriding it bypasses request/lifecycle guards.
    """

    protocol_version = "HTTP/1.1"
    seams: ClassVar[ProxySeams] = ProxySeams()
    engine: ClassVar[Any]
    runtime: ClassVar[Any] = None
    controls: ClassVar[Any] = None
    sessions: ClassVar[Any] = None
    chat_upstream: ClassVar[str | None] = None
    speech_upstream: ClassVar[str | None] = None
    image_upstream: ClassVar[str | None] = None
    restart_requested: ClassVar[bool] = False

    def _forward(self, method: str) -> None:
        path = urlsplit(self.path).path
        origin = self.headers.get("Origin") if self.runtime else None
        if self.runtime and method == "POST" and not same_workspace_origin(origin, self.headers.get("Host")):
            send_json_error(self, 403, "Use this workspace origin", "invalid_request_error")
            return
        try:
            with self.controls.request() if self.controls else nullcontext():
                stage = self.runtime.stage_for(method, path) if self.runtime else None
                with (
                    self.runtime.lifecycle.use(stage, "session_open" if path == "/asr/live/start" else "request")
                    if self.runtime
                    else nullcontext()
                ):
                    self._route_request(method)
        except (RuntimeError, OSError, TimeoutError) as error:
            send_json_error(self, 503, str(error), "service_start_error")

    def _route_request(self, method: str) -> None:
        path = urlsplit(self.path).path
        selected_engine = self.runtime.controls.engine if self.runtime else self.engine
        speech_url = self.runtime.speech_url() if self.runtime else self.speech_upstream
        chat_url = self.runtime.chat_url() if self.runtime else self.chat_upstream
        image_url = (
            self.runtime.image_url() if self.runtime and hasattr(self.runtime, "image_url") else self.image_upstream
        )
        if speech_ui.route(self, method, self.runtime):
            return
        if self._runtime_routes(method, path, selected_engine):
            return
        if self._practice_models(method, path):
            return
        if self.sessions.route(self, method, path, selected_engine):
            return
        if self._static_get(method, path, selected_engine, chat_url):
            return
        self._relay(method, path, selected_engine, speech_url, chat_url, image_url)

    def _runtime_routes(self, method: str, path: str, selected_engine: profile_cfg.AsrStartupEngine) -> bool:
        if not self.runtime:
            return False
        if path == "/workspace/restart":
            if method != "POST":
                send_json_error(self, 405, "Use POST", "invalid_request_error")
                return True
            send_bytes(self, 202, b'{"restarting":true}', "application/json")
            type(self).restart_requested = True
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return True
        if path == "/workspace/generate":
            if method != "POST":
                send_json_error(self, 405, "Use POST", "invalid_request_error")
                return True
            return self._generate()
        if method == "GET" and path == "/":
            http_api.static_get(
                self, speech_views.page("practice").route.rstrip("/"), selected_engine, "llama.cpp", True
            )
            return True
        return bool(
            lifecycle_http.route(self, method, path, self.runtime, self.sessions)
            or delivery.route(self, method, path, self.controls)
        )

    def _generate(self) -> bool:
        url = self.runtime.video_url() if hasattr(self.runtime, "video_url") else None
        if not url:
            send_json_error(self, 503, "Video generation is not part of this workspace", "service_start_error")
            return True
        try:
            body = json.loads(read_request_body(self))
            if not isinstance(body, dict):
                raise ValueError("Generation request must be a JSON object")
            with self.runtime.lifecycle.use("videogen", "request"):
                value = comfyui_generation.generate(url, body, project_cfg.OUTPUT_DIR)
        except ValueError as error:
            send_json_error(self, 400, str(error), "invalid_request_error")
            return True
        send_bytes(self, 200, json.dumps(value).encode(), "application/json")
        return True

    def _practice_models(self, method: str, path: str) -> bool:
        if path != "/practice/models" or not self.controls:
            return False
        try:
            if method == "GET":
                send_bytes(self, 200, json.dumps(self.controls.catalog()).encode(), "application/json")
            elif method == "POST":
                selection = self.controls.select(json.loads(read_request_body(self)))
                send_bytes(self, 202, json.dumps({"switching": selection}).encode(), "application/json")
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                send_json_error(self, 405, "Use GET or POST", "invalid_request_error")
        except (ValueError, TypeError) as error:
            send_json_error(self, 400, str(error), "invalid_request_error")
        except RuntimeError as error:
            send_json_error(self, 409, str(error), "busy")
        return True

    def _static_get(
        self, method: str, path: str, selected_engine: profile_cfg.AsrStartupEngine, chat_url: str | None
    ) -> bool:
        if method == "GET" and path == "/health":
            ready = bool(self.runtime) or selector.backend(selected_engine).ready()
            send_bytes(self, 200 if ready else 503, b'{"service":"asr"}', "application/json")
            return True
        return method == "GET" and bool(
            http_api.static_get(
                self,
                path,
                selected_engine,
                "llama.cpp" if chat_url else "none",
                bool(self.runtime),
                self.runtime.llm_path().name if self.runtime else None,
                self.runtime.chat_url() + "/" if self.runtime else None,
                delivery.plans(self.controls) if self.runtime else None,
            )
        )

    def _relay(
        self,
        method: str,
        path: str,
        selected_engine: profile_cfg.AsrStartupEngine,
        speech_url: str | None,
        chat_url: str | None,
        image_url: str | None = None,
    ) -> None:
        """the browser origin names the workspace port while the image server accepts only its own."""
        read_body = read_request_body if self.seams.read_body is None else self.seams.read_body
        relay = relay_stream if self.seams.relay is None else self.seams.relay
        body = read_body(self)
        if method == "POST" and path in ("/v1/audio/transcriptions", "/api/extra/transcribe"):
            http_api.transcribe(self, body, selected_engine)
            return
        if method == "GET" and path == "/proxy/speech-models" and speech_url:
            relay(
                self,
                method,
                speech_url + "/v1/models" + self.path.removeprefix(path),
                build_forward_headers(self.headers, body),
                body,
                "tts",
            )
            return
        if path == "/v1/audio/speech" and speech_url:
            self._relay_speech(method, body, speech_url, relay)
            return
        if path == "/v1/images/generations" and image_url:
            headers = {k: v for k, v in build_forward_headers(self.headers, body).items() if k.lower() != "origin"}
            relay(self, method, image_url + self.path, headers, body, "image")
            return
        if chat_url:
            relay(self, method, chat_url + self.path, build_forward_headers(self.headers, body), body, "llama-chat")
            return
        send_bytes(self, 404, b'{"error":"ASR service has no chat upstream"}', "application/json")

    def _relay_speech(
        self, method: str, body: bytes, speech_url: str, relay_fn: Callable[..., Any] | None = None
    ) -> None:
        """a named model or a comparison is the test view's direct request. The practice defaults.

        would rewrite its model and delivery, so
        it is relayed untouched.
        """
        relay = (relay_stream if self.seams.relay is None else self.seams.relay) if relay_fn is None else relay_fn
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict) or not isinstance(payload.get("options", {}), dict):
                raise ValueError("Speech request and options must be JSON objects")
            named = payload.get("model")
            direct = payload.get("_comparison") is True or bool(named and named != practice_models.tts_spec()["id"])
            if not direct:
                payload = practice_models.speech_body(payload)
            encoded = json.dumps(payload).encode()
        except (ValueError, TypeError) as error:
            send_json_error(self, 400, str(error), "invalid_request_error")
            return
        relay(
            self,
            method,
            speech_url + self.path,
            build_forward_headers(self.headers, encoded),
            encoded,
            "tts",
            response_headers=streamed_speech_response_headers(payload),
        )


class DispatchServer:
    """Stand-in server for in-process dispatch: shutdown tears the hosted runtime down instead of closing a socket."""

    def __init__(self, on_shutdown: Callable[[], None] | None = None) -> None:
        self._on_shutdown = on_shutdown
        self.server_address = ("127.0.0.1", 0)

    def shutdown(self) -> None:
        if self._on_shutdown is not None:
            self._on_shutdown()


def make_handler(
    engine,
    chat_upstream=None,
    speech_upstream=None,
    controls=None,
    runtime=None,
    image_upstream=None,
    *,
    sessions_factory: Callable[..., Any] | None = None,
):
    """The workspace handler class and its sessions, shared by the socket server and in-process dispatch."""
    sessions = live.Sessions(engine) if sessions_factory is None else sessions_factory(engine)
    handler = type(
        "Handler",
        (_AsrProxyHandler,),
        {
            "engine": engine,
            "runtime": runtime,
            "controls": controls,
            "sessions": sessions,
            "chat_upstream": chat_upstream,
            "speech_upstream": speech_upstream,
            "image_upstream": image_upstream,
        },
    )
    return handler, sessions


def run_proxy(
    engine: profile_cfg.AsrStartupEngine,
    host: str,
    port: int,
    chat_upstream: str | None = None,
    speech_upstream: str | None = None,
    on_server: Callable[[ThreadingHTTPServer], None] | None = None,
    controls: Selection | None = None,
    runtime: object | None = None,
    image_upstream: str | None = None,
    *,
    serve: Callable[..., Any] | None = None,
    sessions_factory: Callable[..., Any] | None = None,
) -> bool:
    """the route tests pass their own runtime double, so this stays the shape run_proxy itself needs."""
    handler, sessions = make_handler(
        engine, chat_upstream, speech_upstream, controls, runtime, image_upstream, sessions_factory=sessions_factory
    )
    serve_fn = serve_proxy if serve is None else serve
    try:
        serve_fn(handler, host, port, chat_upstream or selector.backend(engine).url(), "asr", on_server)
    finally:
        sessions.close()
    return bool(handler.restart_requested)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--engine",
        choices=[item.value for item in profile_cfg.AsrStartupEngine],
        default=speech_cfg.ASR_SERVICE.engine.value,
    )
    parser.add_argument("--port", type=int, default=speech_cfg.ASR_SERVICE.port)
    args = parser.parse_args()
    engine = profile_cfg.AsrStartupEngine(args.engine)
    process = selector.backend(engine).start()
    try:
        run_proxy(engine, speech_cfg.ASR_SERVICE.host, args.port)
    except KeyboardInterrupt:
        pass
    finally:
        if process is not None and process.poll() is None:
            launch_util.kill_process_tree(process.pid)
            process.wait(timeout=15)


if __name__ == "__main__":
    main()
