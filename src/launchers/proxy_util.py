"""Generic JSON-rewriting HTTP proxy plumbing, shared by the service proxies.

- The AUDIOCPP-specific TTS variant lives in tts_proxy.py.
A streaming reply binds each read. A long generation keeps the socket busy, so the bound is idle time
a browser page served from this gateway may use either loopback name for it
"""

import base64
import contextlib
import ipaddress
import json
import select
import socket
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BufferedIOBase
from typing import Any, ClassVar, NamedTuple, Protocol
from urllib.parse import urlsplit

import requests

from src.config import launcher_base as base_cfg
from src.launchers.launch_util import print_ready
from src.launchers.proxy_restart import ProxyRestartController
from src.shared.platform import api as platform_api

RequestScope = Callable[[str, str], AbstractContextManager[object]]
ServerFactory = Callable[[tuple[str, int], type[BaseHTTPRequestHandler]], Any]

STREAM_TIMEOUT = base_cfg.LOCAL_REQUEST_TIMEOUT_S
RELAY_TIMEOUT = base_cfg.LOCAL_REQUEST_TIMEOUT_S


_HOP_BY_HOP_REQUEST_HEADERS = ("host", "content-length", "connection")
_HOP_BY_HOP_RESPONSE_HEADERS = ("content-length", "transfer-encoding", "connection")


def request_token(headers: Message) -> str:
    """The workbench token supplied by header or the saved wb_token cookie."""
    header = headers.get("X-Workbench-Token", "").strip()
    cookie = next(
        (
            part.strip().split("=", 1)[1].strip()
            for part in (headers.get("Cookie") or "").split(";")
            if part.strip().startswith("wb_token=")
        ),
        "",
    )
    return header or cookie


def build_forward_headers(client_headers: Message, body: bytes) -> dict[str, str]:
    headers = {k: v for k, v in client_headers.items() if k.lower() not in _HOP_BY_HOP_REQUEST_HEADERS}
    if body:
        headers.setdefault("Content-Type", "application/json")
    return headers


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def is_loopback_address(host: str) -> bool:
    """Whether a peer address string is this machine's loopback."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback


def same_workspace_origin(origin: str | None, host_header: str | None) -> bool:
    """Whether a browser Origin is this gateway's own page: loopback, on the host header's port.

    Comparing the full netloc would refuse `http://localhost:PORT` when the page was opened on
    `127.0.0.1:PORT`, which is the same server. The port is what identifies the listener here, and a
    page from any other host cannot claim a loopback origin.
    """
    if not origin:
        return True
    parsed = urlsplit(origin)
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in LOOPBACK_HOSTS:
        return False
    _host, _, port = (host_header or "").rpartition(":")
    return not port.isdigit() or parsed.port == int(port)


def send_relayed_body(handler: BaseHTTPRequestHandler, response: requests.Response, body: bytes) -> None:
    """Write one completed upstream response through a proxy handler."""
    handler.send_response(response.status_code)
    relay_response_headers(handler, list(response.headers.items()), len(body))
    handler.end_headers()
    handler.wfile.write(body)


def relay_response_headers(
    handler: BaseHTTPRequestHandler, resp_headers: Iterable[tuple[str, str]], content_length: int
):
    """Write the upstream response headers.

    - Write upstream's response headers, minus hop-by-hop ones (we always
      buffer the body and send our own Content-Length).
    """
    handler.send_header("Access-Control-Allow-Origin", "*")
    for k, v in resp_headers:
        if k.lower() not in _HOP_BY_HOP_RESPONSE_HEADERS:
            handler.send_header(k, v)
    handler.send_header("Content-Length", str(content_length))


class ResponseWriter(Protocol):
    """The response surface a handler or test double exposes to send_bytes."""

    wfile: BufferedIOBase
    close_connection: bool

    def send_response(self, code: int, /, message: str | None = None) -> None: ...

    def send_header(self, keyword: str, value: str, /) -> None: ...

    def end_headers(self) -> None: ...


def send_bytes(
    handler: ResponseWriter,
    status: int,
    body: bytes,
    content_type: str | None = None,
    headers: dict[str, str] | None = None,
):
    handler.send_response(status)
    handler.send_header("Access-Control-Allow-Origin", "*")
    if content_type:
        handler.send_header("Content-Type", content_type)
    for key, value in (headers or {}).items():
        handler.send_header(key, value)
    if status != 304:
        handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    if body:
        handler.wfile.write(body)


def send_json_error(handler: BaseHTTPRequestHandler, status: int, message: str, error_type: str):
    body = json.dumps({"error": {"message": message, "type": error_type}}).encode("utf-8")
    send_bytes(handler, status, body, content_type="application/json")


def forward_upstream_error(handler: BaseHTTPRequestHandler, tag: str, error: requests.RequestException):
    if isinstance(error, requests.HTTPError) and error.response is not None:
        response = error.response
        detail = response.text
        with contextlib.suppress(json.JSONDecodeError):
            detail = json.dumps(response.json(), indent=2)
        print(f"[{tag}] upstream HTTP {response.status_code}:\n{detail}")
        send_bytes(
            handler, response.status_code, response.content, response.headers.get("Content-Type", "application/json")
        )
        return
    reason = str(error)
    print(f"[{tag}] backend unavailable: {reason}")
    send_json_error(handler, 503, f"backend unavailable: {reason}", "backend_unavailable")


def read_request_body(handler: BaseHTTPRequestHandler) -> bytes:
    raw_length = handler.headers.get("Content-Length", "0")
    try:
        length = int(raw_length)
    except ValueError as error:
        raise ValueError("Content-Length must be an integer") from error
    if length < 0:
        raise ValueError("Content-Length must not be negative")
    return handler.rfile.read(length) if length else b""


RELAY_CHUNK_BYTES = 8192


class PreparedRequest(NamedTuple):
    """A request body and the parsed payload a transform produced, when one ran."""

    body: bytes
    payload: dict[str, object] | None


class _SseAudioCounter:
    """Counts decoded PCM bytes in SSE `speech.audio.delta` events.

    - Stats only: a parse problem must never break the relay.
    """

    def __init__(self) -> None:
        self.buffer = b""
        self.audio_bytes = 0

    def feed(self, chunk: bytes) -> None:
        self.buffer += chunk
        *lines, self.buffer = self.buffer.split(b"\n")
        for line in lines:
            if line.startswith(b"data: {") and b"speech.audio.delta" in line:
                self._count(line)

    def _count(self, line: bytes) -> None:
        with contextlib.suppress(Exception):
            event = json.loads(line[6:])
            if not isinstance(event, dict):
                raise ValueError("Expected a JSON object")
            encoded = event.get("audio") or event.get("delta") or ""
            self.audio_bytes += len(base64.b64decode(encoded))


def _send_stream_headers(
    handler: BaseHTTPRequestHandler,
    response: requests.Response,
    chunked: bool,
    length: str | None,
    response_headers: Mapping[str, str] | None = None,
) -> None:
    handler.send_response(response.status_code)
    handler.send_header("Access-Control-Allow-Origin", "*")
    overrides = {name.lower() for name in (response_headers or {})}
    for name, value in response.headers.items():
        if name.lower() not in _HOP_BY_HOP_RESPONSE_HEADERS and name.lower() not in overrides:
            handler.send_header(name, value)
    for name, value in (response_headers or {}).items():
        handler.send_header(name, value)
    if chunked:
        handler.send_header("Transfer-Encoding", "chunked")
    else:
        handler.send_header("Content-Length", str(length))
    handler.end_headers()


def streamed_speech_response_headers(payload: Mapping[str, object]) -> dict[str, str] | None:
    """Describe AudioCpp's raw-PCM transport accurately to browser clients."""
    if payload.get("stream_format") == "audio" and payload.get("response_format") == "pcm":
        return {"Content-Type": "audio/pcm"}
    return None


def _write_chunk(handler: BaseHTTPRequestHandler, chunk: bytes, chunked: bool) -> None:
    handler.wfile.write(b"%X\r\n%s\r\n" % (len(chunk), chunk) if chunked else chunk)
    handler.wfile.flush()


def _watch_client_disconnect(client, response, stopped: threading.Event, disconnected: threading.Event) -> None:
    """Close an upstream response promptly when its downstream client aborts."""
    while not stopped.wait(0.05):
        try:
            readable, _, _ = select.select([client], [], [], 0)
        except (OSError, ValueError):
            readable = [client]
        if not readable:
            continue
        try:
            if client.recv(1, socket.MSG_PEEK):
                continue
        except (BlockingIOError, InterruptedError):
            continue
        except OSError:
            pass
        disconnected.set()
        http_response = getattr(response, "fp", None)
        buffered = getattr(http_response, "fp", None)
        raw = getattr(buffered, "raw", None)
        upstream_socket = getattr(raw, "_sock", None)
        if upstream_socket is not None:
            with contextlib.suppress(OSError):
                upstream_socket.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(Exception):
            response.close()
        return


def _pump_stream(
    handler: BaseHTTPRequestHandler,
    response: requests.Response,
    chunked: bool,
    counter: _SseAudioCounter | None,
    start: float,
    stats: dict[str, float],
) -> None:
    """read1 returns what has arrived instead of waiting for a full chunk, so a token stream.

    reaches the client as it is
    produced.
    """
    first_chunk = True
    while True:
        chunk = response.raw.read1(RELAY_CHUNK_BYTES)
        if not chunk:
            break
        if first_chunk:
            stats["ttfb"] = time.perf_counter() - start
            first_chunk = False
        if counter:
            counter.feed(chunk)
        else:
            stats["audio_bytes"] += len(chunk)
        _write_chunk(handler, chunk, chunked)

    if chunked:
        handler.wfile.write(b"0\r\n\r\n")
        handler.wfile.flush()


def relay_stream(
    handler: BaseHTTPRequestHandler,
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes,
    tag: str,
    response_headers: Mapping[str, str] | None = None,
) -> dict[str, float] | None:
    """Forward one request and stream the response back as it arrives.

    - The buffering run_json_proxy path cannot carry a token stream: every
      server-sent event has to reach the client before the response ends
    - Framing belongs to this side: upstream's Content-Length is reused when it
      has one, otherwise the body is re-chunked. The handler must therefore
      speak HTTP/1.1, or a chunked reply is not valid
    - Returns stats (ttfb, total, audio_bytes, disconnected), or None if
      upstream failed before streaming started.
    """
    start = time.perf_counter()
    try:
        response = requests.request(
            method, url, data=body or None, headers=dict(headers), timeout=STREAM_TIMEOUT, stream=True
        )
        response.raise_for_status()
    except requests.RequestException as error:
        forward_upstream_error(handler, tag, error)
        return None

    stats: dict[str, float] = {"ttfb": 0.0, "total": 0.0, "audio_bytes": 0, "disconnected": 0}

    with response:
        length = response.headers.get("Content-Length")
        chunked = length is None
        is_sse = "text/event-stream" in response.headers.get("Content-Type", "")
        counter = _SseAudioCounter() if is_sse else None
        stopped = threading.Event()
        disconnected = threading.Event()
        watcher = threading.Thread(
            target=_watch_client_disconnect, args=(handler.connection, response, stopped, disconnected), daemon=True
        )
        watcher.start()

        try:
            _send_stream_headers(handler, response, chunked, length, response_headers)
            _pump_stream(handler, response, chunked, counter, start, stats)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            disconnected.set()
        except Exception:
            if not disconnected.is_set():
                raise
        finally:
            stopped.set()
            watcher.join(timeout=0.2)

        if disconnected.is_set():
            handler.close_connection = True
            stats["disconnected"] = 1
            print(f"[{tag}] client canceled; upstream request closed")

        if counter:
            stats["audio_bytes"] = counter.audio_bytes

    stats["total"] = time.perf_counter() - start
    return stats


class ProxyHandlerMixin(BaseHTTPRequestHandler):
    """
    - Shared do_POST/do_GET/do_OPTIONS wiring. Subclasses define `_forward`.
    """

    def _forward(self, method: str) -> None:
        raise NotImplementedError

    restart_controller: ProxyRestartController | None = None
    request_scope: ClassVar[RequestScope | None] = None

    def _dispatch(self, method: str) -> None:
        with ExitStack() as stack:
            scope = type(self).request_scope
            if scope is not None:
                try:
                    stack.enter_context(scope(method, self.path))
                except Exception as error:
                    traceback.print_exc()
                    self.close_connection = True
                    send_json_error(self, 503, str(error), "model_transition_failed")
                    return
            self._forward(method)

    def do_POST(self):
        if not handle_restart(self, "POST", self.restart_controller):
            if self.restart_controller and self.restart_controller.state["status"] == "restarting":
                self.close_connection = True
                send_json_error(self, 503, "Service is restarting; retry after completion", "service_restarting")
                return
            self._dispatch("POST")

    def do_GET(self):
        if not handle_restart(self, "GET", self.restart_controller):
            self._dispatch("GET")

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Content-Length", "0")
        self.end_headers()


class ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    """Refuses to share a port that is already listening.

    - Windows SO_REUSEADDR lets a second server bind a port that is already
      listening, which stacks two servers and sends every request to whichever
      bound first. Every proxy here covers its port, so a taken port has to fail
      the bind loudly instead.
    - POSIX keeps a closed listener in TIME_WAIT after live connections, so
      SO_REUSEADDR is needed there to rebind at once. a listening socket still
      refuses the second bind.
    """

    allow_reuse_address = platform_api.allow_reuse_address()

    def handle_error(self, request, client_address):
        """Ignore expected client disconnects instead of printing a traceback."""
        error_type = sys.exc_info()[0]
        if error_type and issubclass(error_type, (BrokenPipeError, ConnectionAbortedError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


@dataclass(frozen=True)
class ProxyRoute:
    """One proxy listener's handler, bind address, upstream target and tag."""

    handler: type[BaseHTTPRequestHandler]
    listen_ip: str
    listen_port: int
    upstream_url: str
    tag: str
    on_server: Callable[[ThreadingHTTPServer], None] | None = None


@dataclass
class ThreadedServer:
    """A proxy HTTP listener running in a daemon thread in the caller's process."""

    thread: threading.Thread
    stop_event: threading.Event
    server_ref: dict[str, ThreadingHTTPServer]
    on_stop: Callable[[], None] | None = None
    backend: object | None = None

    def stop(self) -> None:
        """Stop the listener, its restart loop and any lazy framework backend."""
        self.stop_event.set()
        server = self.server_ref.get("server")
        if server is not None:
            server.shutdown()
        self.thread.join(timeout=5)
        if self.on_stop is not None:
            self.on_stop()


def serve_proxy(
    handler: type[BaseHTTPRequestHandler],
    listen_ip: str,
    listen_port: int,
    upstream_url: str,
    tag: str,
    on_server: Callable[[ThreadingHTTPServer], None] | None = None,
    *,
    server_factory: ServerFactory | None = None,
    stop_event: threading.Event | None = None,
    quiet: bool = False,
):
    controller = getattr(handler, "restart_controller", None)
    factory = ExclusiveThreadingHTTPServer if server_factory is None else server_factory
    while stop_event is None or not stop_event.is_set():
        with factory((listen_ip, listen_port), handler) as server:
            if on_server:
                on_server(server)
            if controller:
                controller.restart_listener = server.shutdown
            if not quiet:
                print(f"[{tag}] forwarding to {upstream_url}")
                print_ready(tag, port=listen_port)
            server.serve_forever()
        if stop_event is not None and stop_event.is_set():
            return
        if not controller or not controller.listener_requested:
            return
        controller.listener_requested = False


def start_proxy(
    route: ProxyRoute,
    *,
    server_factory: ServerFactory | None = None,
    on_stop: Callable[[], None] | None = None,
    quiet: bool = False,
) -> ThreadedServer:
    """Bind and serve one proxy in a daemon thread, returning its stop handle."""
    stop_event = threading.Event()
    server_ref: dict[str, ThreadingHTTPServer] = {}
    ready = threading.Event()
    failure: dict[str, BaseException] = {}

    def bind(server: ThreadingHTTPServer) -> None:
        server_ref["server"] = server
        if route.on_server:
            route.on_server(server)
        ready.set()

    def run() -> None:
        try:
            serve_proxy(
                route.handler,
                route.listen_ip,
                route.listen_port,
                route.upstream_url,
                route.tag,
                bind,
                server_factory=server_factory,
                stop_event=stop_event,
                quiet=quiet,
            )
        except BaseException as error:
            failure["error"] = error
            ready.set()

    thread = threading.Thread(target=run, name=f"{route.tag}-listener", daemon=True)
    thread.start()
    if not ready.wait(10):
        stop_event.set()
        raise RuntimeError(f"{route.tag} proxy did not bind port {route.listen_port}")
    if "error" in failure:
        raise failure["error"]
    backend = getattr(route.handler, "backend", None)
    return ThreadedServer(thread, stop_event, server_ref, on_stop, backend)


class _JsonProxyHandler(ProxyHandlerMixin):
    """Relay JSON bodies, optionally transforming the request and observing the response.

    set by run_json_proxy on the
    per-run subclass
    """

    upstream_url: ClassVar[str] = ""
    transform: ClassVar[Any] = None
    tag: ClassVar[str] = "proxy"
    on_response: ClassVar[Any] = None
    transform_paths: ClassVar[frozenset[str] | None] = None
    request_scope: ClassVar[Any] = None
    restart_controller: ClassVar[Any] = None

    def _forward(self, method: str) -> None:
        prepared = self._prepare(method)
        if prepared is None:
            return
        body, raw_request = prepared
        self._relay(method, body, raw_request)

    def _applies(self) -> bool:
        return self.transform_paths is None or urlsplit(self.path).path in self.transform_paths

    def _prepare(self, method: str) -> PreparedRequest | None:
        """Read and optionally transform the request. None means a response was already sent.

        transform gets a copy: it may mutate in place, while
          on_response needs the request as the client sent it
        """
        body = read_request_body(self)
        if not (self._applies() and body and (self.transform or self.on_response) and "json" in self._content_type()):
            return PreparedRequest(body, None)
        try:
            raw_request = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            send_json_error(self, 400, "invalid JSON", "invalid_request")
            return None
        if not isinstance(raw_request, dict):
            return PreparedRequest(body, None)
        if not self.transform:
            return PreparedRequest(body, raw_request)
        try:
            payload = self.transform(dict(raw_request))
            encoded = None if payload is None else json.dumps(payload).encode("utf-8")
        except Exception:
            traceback.print_exc()
            send_json_error(self, 500, "proxy error", "proxy_error")
            return None
        if encoded is None:
            send_bytes(self, 204, b"")
            return None
        return PreparedRequest(encoded, raw_request)

    def _content_type(self) -> str:
        return self.headers.get("Content-Type", "").lower()

    def _relay(self, method: str, body: bytes, raw_request: dict[str, object] | None) -> None:
        try:
            response = requests.request(
                method,
                self.upstream_url + self.path,
                data=body if body else None,
                headers=build_forward_headers(self.headers, body),
                timeout=RELAY_TIMEOUT,
            )
            response.raise_for_status()
            resp_body = response.content
            if self.on_response and raw_request is not None:
                self._notify_response(resp_body, raw_request)
            send_relayed_body(self, response, resp_body)
        except requests.RequestException as e:
            forward_upstream_error(self, self.tag, e)
            if self.request_scope is not None and method == "POST":
                raise

    def _notify_response(self, body: bytes, raw_request: dict[str, object]) -> None:
        try:
            response_payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        if not isinstance(response_payload, dict) or self.on_response is None:
            return
        try:
            self.on_response(response_payload, raw_request)
        except Exception:
            traceback.print_exc()

    def log_message(self, format: str, *args: object) -> None:
        print(f"[{self.tag}] {format % args}")


JsonObject = dict[str, object]
Transform = Callable[[JsonObject], JsonObject | None]
OnResponse = Callable[[JsonObject, JsonObject], None]


@dataclass(frozen=True)
class JsonProxyConfig:
    """One JSON proxy handler's relay, transform and lazy backend options."""

    upstream_url: str
    transform: Transform | None = None
    tag: str = "proxy"
    on_response: OnResponse | None = None
    restart_controller: ProxyRestartController | None = None
    transform_paths: frozenset[str] | None = None
    request_scope: RequestScope | None = None
    lazy_backend: object | None = None
    handler_mixin: type | None = None


def json_proxy_handler(config: JsonProxyConfig) -> type[_JsonProxyHandler]:
    """Build one JSON proxy handler class with optional lazy backend ownership."""
    attributes: dict[str, object] = {
        "upstream_url": config.upstream_url,
        "tag": config.tag,
        "on_response": config.on_response,
        "transform_paths": config.transform_paths,
        "request_scope": config.request_scope,
        "restart_controller": config.restart_controller,
    }
    if config.transform is not None:
        attributes["transform"] = staticmethod(config.transform)
    if config.on_response is not None:
        attributes["on_response"] = staticmethod(config.on_response)
    if config.lazy_backend is None or config.handler_mixin is None:
        return type("ProxyHandler", (_JsonProxyHandler,), attributes)
    attributes["backend"] = config.lazy_backend
    return type("ProxyHandler", (config.handler_mixin, _JsonProxyHandler), attributes)


def start_json_proxy(
    service: base_cfg.GenericStartupServiceSettings,
    config: JsonProxyConfig,
    *,
    on_stop: Callable[[], None] | None = None,
    server_factory: ServerFactory | None = None,
    quiet: bool = False,
) -> ThreadedServer:
    """Host one JSON proxy in a daemon thread instead of blocking the caller."""
    handler = json_proxy_handler(config)
    if not quiet:
        print(f"[{config.tag}] service: {service}")
    return start_proxy(
        ProxyRoute(handler, service.listen_ip, service.port, config.upstream_url, config.tag),
        server_factory=server_factory,
        on_stop=on_stop,
        quiet=quiet,
    )


def run_json_proxy(
    service: base_cfg.GenericStartupServiceSettings,
    upstream_url: str,
    transform: Transform | None = None,
    tag: str = "proxy",
    on_response: OnResponse | None = None,
    restart_controller: ProxyRestartController | None = None,
    transform_paths: frozenset[str] | None = None,
    request_scope: RequestScope | None = None,
    on_server: Callable[[ThreadingHTTPServer], None] | None = None,
    *,
    lazy_backend: object | None = None,
    handler_mixin: type | None = None,
    serve: Callable[..., None] | None = None,
):
    """Blocks forever.

    - transform(payload) -> payload or None (None skips upstream and responds 204)
    - Non-JSON bodies pass through untouched
    - on_response(response_payload, raw_request_payload) fires after each
      successful JSON upstream response, with the request as the CLIENT sent
      it (pre-transform)
    - Hook errors are logged, never break the relay.
    plain function attributes would bind as methods and receive self
    """
    config = JsonProxyConfig(
        upstream_url,
        transform,
        tag,
        on_response,
        restart_controller,
        transform_paths,
        request_scope,
        lazy_backend,
        handler_mixin,
    )
    handler = json_proxy_handler(config)
    print(f"[{tag}] service: {service}")
    serve_fn = serve_proxy if serve is None else serve
    serve_fn(handler, service.listen_ip, service.port, upstream_url, tag, on_server)


def handle_restart(handler: BaseHTTPRequestHandler, method: str, controller: ProxyRestartController | None) -> bool:
    if urlsplit(handler.path).path != "/proxy/restart":
        return False

    def local_host(value: str) -> bool:
        return value in ("localhost", "127.0.0.1", "::1")

    origin = handler.headers.get("Origin")
    host = urlsplit("//" + handler.headers.get("Host", "")).hostname or ""
    if (
        not ipaddress.ip_address(handler.client_address[0]).is_loopback
        or not local_host(host)
        or (origin and not local_host(urlsplit(origin).hostname or ""))
    ):
        handler.close_connection = True
        send_json_error(handler, 403, "Restart management is local-only", "forbidden")
        return True
    if controller is None:
        handler.close_connection = True
        send_json_error(handler, 501, "This launcher does not support restart management", "unsupported")
        return True
    try:
        if method == "POST":
            if (
                handler.headers.get_content_type() != "application/json"
                or not 0 < int(handler.headers.get("Content-Length", "0")) <= 1024
            ):
                raise ValueError("Expected a small JSON object with a restart target")
            payload = json.loads(read_request_body(handler))
            if (
                not isinstance(payload, dict)
                or set(payload) != {"target"}
                or payload["target"] not in ("backend", "proxy", "both")
            ):
                raise ValueError("Expected target: backend, proxy or both")
            controller.start(payload["target"])
        send_bytes(
            handler, 202 if method == "POST" else 200, json.dumps(controller.snapshot()).encode(), "application/json"
        )
    except BlockingIOError as error:
        send_json_error(handler, 409, str(error), "restart_in_progress")
    except (ValueError, UnicodeDecodeError) as error:
        handler.close_connection = True
        send_json_error(handler, 400, str(error), "invalid_restart")
    return True
