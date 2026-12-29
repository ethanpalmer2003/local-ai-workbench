"""Lazy llama.cpp proxy: covers the client port and starts llama-server on demand.

- Answers /health and /v1/models from every coding profile without loading weights
- The first request for a model starts that profile on the internal port, waits
  for readiness, then streams the reply untouched. A request for another profile
  unloads the old server first
- Stops llama-server after `idle-timeout-s` with nothing in flight, giving VRAM back
what another launcher names to run this proxy as its own process
"""

import argparse
import contextlib
import json
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any, ClassVar

from scripts.config import launcher_base as base_cfg
from scripts.config.llamacpp import profiles as llama_profiles
from scripts.launchers.launch_util import backend_running, kill_process_tree, kill_processes_on_ports, launch_module
from scripts.launchers.llamacpp import llamacpp
from scripts.launchers.proxy_util import (
    ProxyHandlerMixin,
    build_forward_headers,
    read_request_body,
    relay_stream,
    send_bytes,
    serve_proxy,
)

TAG = "llamacpp-proxy"
IDLE_POLL_SECONDS = 30

MODULE = "scripts.launchers.llamacpp.llamacpp_proxy"
TITLE = "LlamaCpp Proxy"


class UnknownModelError(ValueError):
    """A request named a model that none of the configured profiles serves."""

    def __init__(self, model: str, available: list[str]) -> None:
        self.model = model
        self.available = available
        choices = ", ".join(available) or "none"
        super().__init__(f"Model '{model}' is not available; configured models: {choices}")


def running() -> bool:
    """True when a proxy already answers the client port."""
    return backend_running(int(base_cfg.LLAMACPP_SERVICE.port))


def start(
    args: argparse.Namespace,
    port: int | None = None,
    *,
    config_argv: Callable[[argparse.Namespace], list[str]] | None = None,
    launch: Callable[..., subprocess.Popen[Any]] | None = None,
) -> subprocess.Popen[Any]:
    """Run this proxy with another launcher's server-config flags."""
    extra_args = (llamacpp.config_argv if config_argv is None else config_argv)(args)
    if port is not None:
        extra_args.extend(["--port", str(port)])
    return (launch_module if launch is None else launch)(MODULE, TITLE, extra_args=extra_args)


def _coding_configs(args: argparse.Namespace, active: llamacpp.LlamaConfig, port: int) -> list[llamacpp.LlamaConfig]:
    """The active coding profile first, then every other distinct coding model alias."""
    configs = [active]
    seen = {active.alias.casefold()}
    for name in llama_profiles.LLAMACPP_PROFILES:
        if name == active.name:
            continue
        profile_args = argparse.Namespace(**{**vars(args), "ini_profile": name})
        conf = llamacpp.config_from_args(profile_args, port=port)
        key = conf.alias.casefold()
        if key in seen:
            continue
        seen.add(key)
        configs.append(conf)
    return configs


def _request_model(body: bytes) -> str | None:
    """The model id named by an OpenAI-style JSON request body, if any."""
    if not body:
        return None
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        return None
    return model.strip()


class Backend:
    """llama-server's lifecycle behind the proxy's client port."""

    def __init__(self, conf: llamacpp.LlamaConfig | Sequence[llamacpp.LlamaConfig], idle_timeout_s: int) -> None:
        configs = [conf] if isinstance(conf, llamacpp.LlamaConfig) else list(conf)
        if not configs:
            raise ValueError("At least one llama.cpp profile is required")
        self._configs: tuple[llamacpp.LlamaConfig, ...] = tuple(configs)
        self._by_key: dict[str, llamacpp.LlamaConfig] = {}
        for item in self._configs:
            for key in (item.alias, item.name):
                self._by_key.setdefault(key.casefold(), item)
        self._current = self._configs[0]
        self.idle_timeout_s = idle_timeout_s
        self._lock = threading.Condition()
        self._in_flight = 0
        self._last_used = time.monotonic()
        self._proc: subprocess.Popen[Any] | None = None

    @property
    def conf(self) -> llamacpp.LlamaConfig:
        return self._current

    @property
    def port(self) -> int:
        return self._current.port

    @property
    def loaded(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def model_ids(self) -> list[str]:
        return list(dict.fromkeys(item.alias for item in self._configs))

    def resolve(self, model: str | None) -> llamacpp.LlamaConfig:
        """Resolve a request's model id, or the active profile when omitted."""
        if not model:
            return self._configs[0]
        conf = self._by_key.get(model.casefold())
        if conf is None:
            raise UnknownModelError(model, self.model_ids)
        return conf

    def acquire(self, model: str | None = None) -> None:
        """Block until the requested profile's llama-server is ready, counting one request in flight."""
        target = self.resolve(model)
        with self._lock:
            while self.loaded and self._in_flight > 0 and self._current.alias.casefold() != target.alias.casefold():
                self._lock.wait()
            if self._current.alias.casefold() != target.alias.casefold():
                if self.loaded:
                    self._stop()
                self._current = target
            if not self.loaded:
                self._start()
            self._in_flight += 1
            self._last_used = time.monotonic()

    def release(self) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)
            self._last_used = time.monotonic()
            self._lock.notify_all()

    def _start(self) -> None:
        """Caller holds the lock.

        MERGE keeps the server windowless and lets the job object take it down with this proxy."""
        print(f"[{TAG}] loading profile '{self._current.name}' on port {self.port}")
        self._proc = llamacpp.launch(conf=self._current, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE)

    def _stop(self) -> None:
        """Caller holds the lock.

        a forced tree kill clears the tree, but the harness terminal's sandbox
          denies it. The direct handle is the fallback that still works

        keep an unkillable server registered: dropping it would leak its
          VRAM and let the next request stack a second one on the port
        """
        proc = self._proc
        if proc is None:
            return

        if proc.poll() is None:
            kill_process_tree(proc.pid)

        if proc.poll() is None:
            proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                _ = proc.wait(timeout=10)

        kill_processes_on_ports(self.port)

        if proc.poll() is None:
            print(f"[{TAG}] WARN: llama-server {proc.pid} survived the unload; keeping it loaded")
            return

        self._proc = None
        print(f"[{TAG}] llama-server stopped")

    def stop_if_idle(self) -> None:
        with self._lock:
            if not self.loaded or self._in_flight > 0:
                return

            idle_for = time.monotonic() - self._last_used
            if idle_for < self.idle_timeout_s:
                return

            print(f"[{TAG}] idle {int(idle_for)}s - unloading")
            self._stop()


class Handler(ProxyHandlerMixin):
    """re-chunked replies need HTTP/1.1. The buffering proxies stay on 1.0.

    the mixin prints `[tag]`. This module's tag
    names the backend in the log
    """

    protocol_version = "HTTP/1.1"
    tag = TAG

    backend: ClassVar[Backend]

    def _forward(self, method: str) -> None:
        """the caller hung up mid-stream (a canceled request). There is.

        nothing to report and this connection
        cannot be reused.
        """
        path = self.path.split("?", 1)[0]

        if method == "GET" and path == "/health":
            self._send_health()
            return

        if method == "GET" and path == "/v1/models":
            self._send_models()
            return

        body = read_request_body(self)
        try:
            self.backend.acquire(_request_model(body))
        except UnknownModelError as error:
            self._send_model_not_found(error)
            return
        try:
            relay_stream(
                self,
                method,
                f"http://127.0.0.1:{self.backend.port}{self.path}",
                build_forward_headers(self.headers, body),
                body,
                TAG,
            )
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        finally:
            self.backend.release()

    def _send_model_not_found(self, error: UnknownModelError) -> None:
        payload = {
            "error": {
                "message": str(error),
                "type": "invalid_request_error",
                "param": "model",
                "code": "model_not_found",
            }
        }
        send_bytes(self, 404, json.dumps(payload).encode("utf-8"), content_type="application/json")

    def _send_health(self) -> None:
        payload = {
            "status": "ok",
            "backend": "loaded" if self.backend.loaded else "unloaded",
            "profile": self.backend.conf.name,
            "models": self.backend.model_ids,
            "idle_timeout_s": self.backend.idle_timeout_s,
        }
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), content_type="application/json")

    def _send_models(self) -> None:
        """from the configured profiles, so discovery costs no model load."""
        entries = [{"id": alias, "object": "model", "owned_by": "llamacpp"} for alias in self.backend.model_ids]
        body = json.dumps({"object": "list", "data": entries}).encode("utf-8")
        send_bytes(self, 200, body, content_type="application/json")


def _watch_idle(backend: Backend) -> None:
    while True:
        time.sleep(min(IDLE_POLL_SECONDS, backend.idle_timeout_s))
        backend.stop_if_idle()


def main() -> None:
    service = base_cfg.LLAMACPP_SERVICE

    parser = argparse.ArgumentParser(
        description="Lazy llama.cpp proxy: starts llama-server on the first request that needs it."
    )
    parser.add_argument("--port", type=int, default=service.port)
    parser.add_argument(
        "--idle-timeout-s",
        type=int,
        default=service.idle_timeout_s,
        help="Unload llama-server after this many seconds with nothing in flight.",
    )
    llamacpp.add_config_args(parser)
    args = parser.parse_args()

    conf = llamacpp.config_from_args(args, port=service.internal_port)
    configs = _coding_configs(args, conf, service.internal_port)
    backend = Backend(configs, args.idle_timeout_s)
    Handler.backend = backend

    threading.Thread(target=_watch_idle, args=(backend,), daemon=True).start()

    kill_processes_on_ports(args.port)
    print(f"[{TAG}] profiles serve models: {', '.join(backend.model_ids)}")
    print(f"[{TAG}] lazy start; idle unload {args.idle_timeout_s}s")

    serve_proxy(Handler, service.listen_ip, args.port, f"http://127.0.0.1:{conf.port}", TAG)


if __name__ == "__main__":
    main()
