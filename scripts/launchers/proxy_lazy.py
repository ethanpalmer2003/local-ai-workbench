"""Shared lifecycle and handler helpers for lazy model proxies."""

import contextlib
import json
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit

from scripts.launchers.launch_util import kill_process_tree, kill_processes_on_ports
from scripts.launchers.proxy_util import (
    ExclusiveThreadingHTTPServer,
    ProxyHandlerMixin,
    build_forward_headers,
    read_request_body,
    relay_stream,
    send_bytes,
)

IDLE_POLL_SECONDS = 30


class LazyBackend:
    """Shared proxied backend lifecycle: in-flight tracking, idle stop and unload."""

    def __init__(
        self, port: int, idle_timeout_s: int, *, tag: str, name: str, stopped_message: str, idle_message: str
    ) -> None:
        self.port = port
        self.idle_timeout_s = idle_timeout_s
        self._tag = tag
        self._name = name
        self._stopped_message = stopped_message
        self._idle_message = idle_message
        self._lock = threading.Condition()
        self._in_flight = 0
        self._last_used = time.monotonic()
        self._proc: subprocess.Popen[Any] | None = None

    @property
    def loaded(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start_backend(self) -> None:
        """Start the framework backend directly, without counting an in-flight request."""
        with self._lock:
            if not self.loaded:
                self._start()
            self._last_used = time.monotonic()

    def stop_backend(self) -> None:
        """Stop the framework backend directly while leaving its proxy listener running."""
        with self._lock:
            if self.loaded:
                self._stop()

    def load_model(self, model: str | None = None) -> None:
        """Load the selected model while leaving framework ownership separate."""
        _ = model
        self.start_backend()

    def unload_model(self) -> None:
        """Unload the active model while leaving the proxy listener running."""
        self.stop_backend()

    def acquire(self, _model: str | None = None) -> None:
        """Start the backend if needed. Subclasses may select a model from this argument."""
        with self._lock:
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
        raise NotImplementedError

    def health_extra(self) -> dict[str, Any]:
        return {}

    def unload_extra(self) -> dict[str, Any]:
        return {}

    def models_payload(self) -> dict[str, Any]:
        raise NotImplementedError

    def _stop(self) -> None:
        """Caller holds the lock."""
        proc = self._proc
        if proc is None:
            return
        if proc.poll() is None:
            kill_process_tree(proc.pid)
        if proc.poll() is None:
            proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=10)
        kill_processes_on_ports(self.port)
        if proc.poll() is None:
            print(f"[{self._tag}] WARN: {self._name} {proc.pid} survived the unload; keeping it loaded")
            return
        self._proc = None
        print(f"[{self._tag}] {self._stopped_message}")

    def close(self) -> None:
        """Stop the owned backend and release its process tree."""
        with self._lock:
            self._stop()

    def unload_waiting(self, wait_s: float) -> str:
        """Wait for in-flight requests, then stop the backend."""
        deadline = time.monotonic() + max(0.0, wait_s)
        with self._lock:
            while self._in_flight > 0 and time.monotonic() < deadline:
                self._lock.wait(timeout=max(0.0, deadline - time.monotonic()))
            if self._in_flight > 0:
                return "busy"
            if not self.loaded:
                self._proc = None
                return "not loaded"
            self._stop()
            return "unloaded" if not self.loaded else "stuck"

    def stop_if_idle(self) -> None:
        with self._lock:
            if not self.loaded or self._in_flight > 0:
                return
            idle_for = time.monotonic() - self._last_used
            if idle_for < self.idle_timeout_s:
                return
            print(f"[{self._tag}] idle {int(idle_for)}s - {self._idle_message}")
            self._stop()


class ProcessLazyBackend(LazyBackend):
    """Lazy backend backed by a framework launcher callback."""

    def __init__(
        self,
        port: int,
        idle_timeout_s: int,
        *,
        tag: str,
        name: str,
        start: Callable[[], Any],
        models: Callable[[], dict[str, Any]],
        extra: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(
            port, idle_timeout_s, tag=tag, name=name, stopped_message=f"{name} stopped", idle_message="unloading"
        )
        self._start_backend = start
        self._models = models
        self._extra = extra or (lambda: {})

    def _start(self) -> None:
        self._proc = self._start_backend()

    def models_payload(self) -> dict[str, Any]:
        return self._models()

    def health_extra(self) -> dict[str, Any]:
        return self._extra()

    def restart(self) -> None:
        with self._lock:
            self._stop()
            self._start()


class LazyManagementMixin(ProxyHandlerMixin):
    """Health, model discovery and unload routes shared by lazy proxies."""

    protocol_version = "HTTP/1.1"
    tag = ""
    default_unload_wait_s: ClassVar[float] = 90.0
    models_paths: ClassVar[tuple[str, ...]] = ("/v1/models",)
    unload_paths: ClassVar[frozenset[str]] = frozenset(
        {"/unload", "/v1/unload", "/v1/models/unload", "/sdcpp/v1/models/unload"}
    )
    backend: ClassVar[LazyBackend]

    def _lazy_control(self, method: str) -> bool:
        path = self.path.split("?", 1)[0]
        if method == "GET" and path == "/health":
            self._send_health()
            return True
        if method == "GET" and path in self.models_paths:
            self._send_models()
            return True
        if method == "POST" and path in self.unload_paths:
            read_request_body(self)
            self._send_unload()
            return True
        return False

    def _send_models(self) -> None:
        self._send_json(self.backend.models_payload())

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        send_bytes(self, status, json.dumps(payload).encode("utf-8"), content_type="application/json")

    def _send_error(
        self, status: int, message: str, code: str, *, error_type: str = "server_error", param: str | None = None
    ) -> None:
        error: dict[str, Any] = {"message": message, "type": error_type, "code": code}
        if param is not None:
            error["param"] = param
        self._send_json({"error": error}, status)

    def _backend_state(self) -> str:
        return "loaded" if self.backend.loaded else "unloaded"

    def _send_health(self) -> None:
        payload = {
            "status": "ok",
            "backend": self._backend_state(),
            "idle_timeout_s": self.backend.idle_timeout_s,
            **self.backend.health_extra(),
        }
        self._send_json(payload)

    def _send_unload(self) -> None:
        raw = parse_qs(urlsplit(self.path).query).get("wait", [None])[0]
        try:
            wait_s = self.default_unload_wait_s if raw is None else float(raw)
        except ValueError:
            self._send_error(400, "wait must be a number of seconds", "invalid_request")
            return
        status = self.backend.unload_waiting(wait_s)
        code = 200 if status in ("unloaded", "not loaded") else 409 if status == "busy" else 503
        payload = {"status": status, "backend": self._backend_state(), **self.backend.unload_extra()}
        self._send_json(payload, code)


class LazyHandler(LazyManagementMixin):
    """Handler half shared by lazy model proxies."""

    def _forward(self, method: str) -> None:
        if self._lazy_control(method):
            return
        body = read_request_body(self)
        self._serve_request(method, body)

    def _serve_request(self, method: str, body: bytes) -> None:
        try:
            self.backend.acquire()
        except (RuntimeError, TimeoutError) as error:
            self._send_error(503, str(error), "backend_unavailable")
            return
        self._relay(method, body)

    def _relay(self, method: str, body: bytes) -> None:
        try:
            relay_stream(
                self,
                method,
                f"http://127.0.0.1:{self.backend.port}{self.path}",
                build_forward_headers(self.headers, body),
                body,
                self.tag,
            )
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        finally:
            self.backend.release()


class LazyExistingMixin(LazyManagementMixin):
    """Overlay for an existing proxy handler: lazy backend only starts for POST requests."""

    def _forward(self, method: str) -> None:
        if self._lazy_control(method):
            return
        if method != "POST":
            super()._forward(method)
            return
        try:
            self.backend.acquire()
        except (RuntimeError, TimeoutError) as error:
            self._send_error(503, str(error), "backend_unavailable")
            return
        try:
            super()._forward(method)
        finally:
            self.backend.release()


def _watch_idle(backend: LazyBackend, stop_event: threading.Event) -> None:
    while not stop_event.wait(min(IDLE_POLL_SECONDS, backend.idle_timeout_s)):
        backend.stop_if_idle()


@dataclass
class ThreadedProxy:
    """A lazy proxy HTTP listener running on its own thread in the caller's process."""

    server: ExclusiveThreadingHTTPServer
    thread: threading.Thread
    stop_event: threading.Event
    backend: LazyBackend

    def stop(self) -> None:
        """Close the listener and any framework backend it started."""
        self.stop_event.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.backend.close()


def start_lazy_proxy(
    handler: type[LazyHandler],
    backend: LazyBackend,
    listen_ip: str,
    public_port: int,
    internal_port: int,
    tag: str,
    *,
    quiet: bool = False,
) -> ThreadedProxy:
    """Bind one lazy proxy port and serve it from a daemon thread."""
    handler.backend = backend
    server = ExclusiveThreadingHTTPServer((listen_ip, public_port), handler)
    stop_event = threading.Event()
    threading.Thread(target=_watch_idle, args=(backend, stop_event), daemon=True).start()
    thread = threading.Thread(target=server.serve_forever, name=f"{tag}-listener", daemon=True)
    thread.start()
    if not quiet:
        print(f"[{tag}] forwarding to http://127.0.0.1:{internal_port}", flush=True)
        print(f"[{tag}] listening on {listen_ip}:{public_port}", flush=True)
    return ThreadedProxy(server, thread, stop_event, backend)


def serve_lazy_proxy(
    handler: type[LazyHandler], backend: LazyBackend, listen_ip: str, public_port: int, internal_port: int, tag: str
) -> None:
    kill_processes_on_ports(public_port)
    proxy = start_lazy_proxy(handler, backend, listen_ip, public_port, internal_port, tag)
    try:
        proxy.thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        proxy.stop()
