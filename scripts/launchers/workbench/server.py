"""Local workbench HTTP server: dashboard, actions, and the loopback gateway for local network access.

Loopback clients on this PC need no token. LAN clients need the token for every route except practice.
"""

import argparse
import base64
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import secrets
import socket
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from typing import Any
from urllib.parse import SplitResult, parse_qs, urlsplit

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.shared import memory_units
from scripts.launchers import launch_util
from scripts.launchers.proxy_util import (
    ExclusiveThreadingHTTPServer,
    is_loopback_address,
    request_token,
    send_bytes,
    send_json_error,
)
from scripts.launchers.runtime import memory_consumers
from scripts.launchers.runtime.browser import open_browser
from scripts.launchers.speech.asr.shared import practice_models
from scripts.launchers.workbench import (
    actions,
    api,
    code_review,
    documents,
    endpoints,
    engine_view,
    harnesses,
    nonlocal_usage,
    output_images,
    speech_assets,
    taxonomy_view,
)
from scripts.launchers.workbench.speech_assets import asset_path, practice_mount, practice_public

UI_DIR = project_cfg.WORKBENCH_UI_DIR
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
ENV_FILE = project_cfg.DATA_DIR / ".env"
LOGIN_PAGE = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title></title>'
    b"<style>html,body{margin:0;min-height:100%;background:#11151c}</style></head><body><script>"
    b"(async()=>{const token=(prompt('Workbench token (WORKBENCH_TOKEN on the PC):')??'').trim();"
    b"if(!token)return;const login=await fetch('/api/token',{method:'POST',"
    b"headers:{'Content-Type':'application/json'},body:JSON.stringify({token})}).catch(()=>null);"
    b"if(!login||!login.ok)return;try{localStorage.setItem('workbench-token',token)}catch(_){}"
    b"location.reload()})();</script></body></html>"
)


def _workbench_token_env() -> str:
    """The environment override for the workbench token, or an empty string when unset."""
    return os.environ.get("WORKBENCH_TOKEN", "")


def _env_value(key: str) -> str:
    """A local setting from the process environment or the env file under DATA_DIR."""
    env = os.environ.get(key, "").strip()
    if env:
        return env
    if not ENV_FILE.is_file():
        return ""
    for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip().strip("\"'")
    return ""


def _workbench_token() -> str:
    """The access token: `WORKBENCH_TOKEN` env wins, else the value in the env file under DATA_DIR."""
    env = _workbench_token_env()
    if env:
        return env
    value = _env_value("WORKBENCH_TOKEN")
    if value:
        return value
    text = ENV_FILE.read_text(encoding="utf-8", errors="replace") if ENV_FILE.is_file() else ""
    token = secrets.token_urlsafe(32)
    with ENV_FILE.open("a", encoding="utf-8") as stream:
        if text and not text.endswith("\n"):
            stream.write("\n")
        stream.write(f"WORKBENCH_TOKEN={token}\n")
    return token


def _gateway_port(service_id: str) -> int | None:
    """Loopback port behind the gateway for one service, or None when the service is unknown.

    Kobold's gateway port is its Lite UI server. Practice never reaches here: mounted paths dispatch in-process.
    """
    endpoint = endpoints.ALL_SERVICE_ENDPOINTS.get(service_id)
    if endpoint is None or not endpoint.gateway:
        return None
    if service_id == "koboldcpp" and endpoint.internal_port is not None:
        return endpoint.internal_port
    return endpoint.port


def _routable(address: str) -> bool:
    """Whether the address is a concrete local IPv4 address other machines can reach."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not (parsed.is_loopback or parsed.is_unspecified)


def _routed_lan_ip() -> str:
    """The local address selecting this machine's default route, or "" when there is none."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
        except OSError:
            return ""
    return address if _routable(address) else ""


def _lan_ip() -> str:
    """This machine's primary LAN address, or WORKBENCH_LAN_IP from env/data/.env when set.

    Debian-family hosts map the hostname to 127.0.1.1, which other machines cannot reach.
    """
    override = _env_value("WORKBENCH_LAN_IP")
    if override:
        return override
    try:
        hostname_ip = socket.gethostbyname(socket.gethostname())
    except OSError:
        return socket.gethostname()
    if _routable(hostname_ip):
        return hostname_ip
    return _routed_lan_ip() or hostname_ip


DEFAULT_TAIL = 200
QUERY_ROUTES = frozenset({"/api/log-tail", "/api/runs", "/api/output-images", "/api/output-image-info"})
MAX_ACTION_BYTES = 4096


def _memory_consumers() -> dict[str, Any]:
    """RAM and VRAM consumers with Workbench listeners and model processes labeled."""
    return api.cached("memory-consumers", 15, _build_memory_consumers)


def _build_memory_consumers() -> dict[str, Any]:
    labels = api.ui_metadata().get("service_labels", {})
    endpoints = api.SERVICE_ENDPOINTS
    ports = sorted(
        {port for endpoint in endpoints.values() for port in (endpoint.port, endpoint.internal_port) if port}
    )
    pids_by_port = launch_util.listening_pids_by_port(ports)
    roles: dict[int, str] = {}
    for service_id, endpoint in endpoints.items():
        label = str(labels.get(service_id, service_id))
        for pid in pids_by_port.get(endpoint.port, []):
            roles.setdefault(int(pid), f"{label} listener")
        if endpoint.internal_port is not None:
            for pid in pids_by_port.get(endpoint.internal_port, []):
                roles.setdefault(int(pid), f"{label} model")
    return memory_consumers.usage(workbench_pid=os.getpid(), roles=roles)


API_ROUTES: dict[str, Callable[[], object]] = {
    "/api/health": lambda: {"ok": True},
    "/api/status": api.status,
    "/api/models": api.model_rows,
    "/api/vram-measurements": api.measurement_rows,
    "/api/llm-test-data": api.llm_test_rows,
    "/api/engines": engine_view.payload,
    "/api/services": api.service_rows,
    "/api/actions": actions.snapshot,
    "/api/runs": api.recent_runs,
    "/api/logs": api.log_rows,
    "/api/docs": documents.rows,
    "/api/review": code_review.rows,
    "/api/ui": api.ui_metadata,
    "/api/taxonomy": taxonomy_view.payload,
    "/api/speech-models": actions.practice_catalog,
    "/api/speech-lifecycle": actions.practice_lifecycle,
    "/api/sub-usage": nonlocal_usage.usage,
    "/api/memory-consumers": _memory_consumers,
}


@dataclass(frozen=True)
class ServerSeams:
    """Optional token, gateway and action collaborators for one workbench handler."""

    token: Callable[[], str] | None = None
    request: Callable[..., requests.Response] | None = None
    practice_handler: Callable[[], tuple[Any, Any] | None] | None = None
    practice_stage: Callable[[str, str], dict[str, Any]] | None = None
    practice_priority_order: Callable[[list[str]], dict[str, Any]] | None = None
    practice_combination: Callable[[str], dict[str, Any]] | None = None
    practice_load_combination: Callable[[str], dict[str, Any]] | None = None
    practice_default: Callable[[], dict[str, Any]] | None = None
    start_many: Callable[[list[str]], dict[str, Any]] | None = None
    memory_unit: Callable[[str], str] | None = None
    image_profile: Callable[[str], dict[str, Any]] | None = None
    save_image: Callable[[bytes, str], str] | None = None


@dataclass(frozen=True)
class RunsQuery:
    view: str | None = None
    content: tuple[str, ...] = ()
    media: tuple[str, ...] = ()


def _csv_parameter(values: dict[str, list[str]], name: str) -> tuple[str, ...]:
    raw = values.get(name, [])
    return tuple(part for chunk in raw for part in chunk.split(",") if part)


def _runs_query(query: str) -> RunsQuery:
    values = parse_qs(query)
    return RunsQuery(
        view=values.get("view", [None])[0],
        content=_csv_parameter(values, "content"),
        media=_csv_parameter(values, "media"),
    )


class WorkbenchHandler(BaseHTTPRequestHandler):
    """Serve the dashboard shell and its read-only API."""

    seams: ServerSeams = ServerSeams()

    def _token(self) -> str:
        return _workbench_token() if self.seams.token is None else self.seams.token()

    def _client_is_loopback(self) -> bool:
        """Whether this connection comes from this machine, which needs no token."""
        return is_loopback_address(self.client_address[0])

    def _authorized(self) -> bool:
        """This PC's loopback needs no token; remote clients need the token. Only practice is public."""
        if self._client_is_loopback():
            return True
        return hmac.compare_digest(request_token(self.headers), self._token())

    def _gateway_authorized(self, path: str) -> bool:
        """Gateway access: loopback is open, practice is public, everything else needs the token."""
        mount = practice_mount(path)
        return self._authorized() or (mount is not None and practice_public(mount))

    def _gateway_unauthorized(self) -> None:
        """A browser navigation gets the token prompt; API fetches get the JSON 401."""
        if "text/html" in self.headers.get("Accept", ""):
            send_bytes(self, 401, LOGIN_PAGE, "text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
            return
        send_json_error(self, 401, "Workbench token required", "unauthorized")

    def _send_conditional(self, body: bytes, content_type: str, cache_control: str) -> None:
        """Send body with a strong ETag, or an empty 304 when the caller's copy still matches."""
        etag = '"' + hashlib.sha256(body).hexdigest() + '"'
        headers = {"ETag": etag, "Cache-Control": cache_control}
        if self.headers.get("If-None-Match") == etag:
            send_bytes(self, 304, b"", None, headers=headers)
        else:
            send_bytes(self, 200, body, content_type, headers=headers)

    def _practice_route(self, method: str) -> bool:
        """Handle one mounted speech request when the path is speech surface. False when it is not."""
        mount = practice_mount(self.path)
        if mount is None:
            return False
        if not self._authorized() and not practice_public(mount):
            send_json_error(self, 401, "Workbench token required", "unauthorized")
            return True
        if method == "GET":
            pure = mount.split("?", 1)[0]
            item = speech_assets.entry(pure)
            if item is not None:
                target, content_type = item
                self._send_conditional(target.read_bytes(), content_type, "private, max-age=0, must-revalidate")
                return True
        self._dispatch_practice(method, mount)
        return True

    def do_GET(self) -> None:
        """Serve the shell and its assets only with the token. Unauthenticated root visits get a blank token prompt."""
        parsed = urlsplit(self.path)
        if self._practice_route("GET"):
            return
        if parsed.path.startswith("/api/"):
            if not self._authorized():
                send_json_error(self, 401, "Workbench token required", "unauthorized")
                return
            self._api(parsed.path, parsed.query)
            return
        if parsed.path.startswith("/gateway/"):
            if not self._gateway_authorized(parsed.path):
                self._gateway_unauthorized()
                return
            self._proxy("GET", parsed.path, parsed.query)
            return
        target = asset_path(parsed.path)
        if target is None:
            if self._authorized():
                send_bytes(self, 404, b"Not found", "text/plain; charset=utf-8")
            else:
                send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        if not self._authorized():
            if parsed.path in ("/", "/index.html"):
                send_bytes(self, 401, LOGIN_PAGE, "text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
            else:
                send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self._send_conditional(target.read_bytes(), content_type, "private, max-age=0, must-revalidate")

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        if self._practice_route("POST"):
            return
        if parsed.path.startswith("/gateway/"):
            if not self._gateway_authorized(parsed.path):
                send_json_error(self, 401, "Workbench token required", "unauthorized")
                return
            self._proxy("POST", parsed.path, parsed.query)
            return
        if parsed.path == "/api/token":
            self._guarded(self._token_login)
            return
        if parsed.path == "/api/token/clear":
            self._guarded(self._token_logout)
            return
        self._dispatch_post(parsed)

    def _authorized_post(self, handler: Callable[[], None]) -> None:
        """Gate one workbench POST route by token, then map its errors."""
        if not self._authorized():
            send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        self._guarded(handler)

    def _dispatch_post(self, parsed: SplitResult) -> None:
        """Token-gated workbench POST routes beyond token login."""
        speech_handlers: dict[str, Callable[[], None]] = {
            "/api/speech-stage": self._speech_stage,
            "/api/speech-combination": self._speech_combination,
            "/api/speech-load-combination": self._speech_load_combination,
            "/api/speech-default": self._speech_default,
        }
        speech_handler = speech_handlers.get(parsed.path)
        if speech_handler is not None:
            self._authorized_post(speech_handler)
            return
        simple_handlers: dict[str, Callable[[], None]] = {
            "/api/image-file-info": self._image_file_info,
            "/api/generate-image": self._generate_image,
            "/api/memory-unit": self._set_memory_unit,
        }
        simple_handler = simple_handlers.get(parsed.path)
        if simple_handler is not None:
            self._authorized_post(simple_handler)
            return
        if parsed.path not in ("/api/action", "/api/start-many", "/api/harness"):
            send_json_error(self, 404, f"Unknown API route: {parsed.path}", "not_found")
            return
        self._authorized_post(lambda: self._dispatch(parsed.path))

    def _guarded(self, run: Callable[[], None]) -> None:
        """Run one POST handler, mapping its failures onto the API error shapes."""
        try:
            run()
        except FileNotFoundError:
            send_json_error(self, 404, "File not found", "not_found")
        except (ValueError, KeyError, TypeError) as error:
            send_json_error(self, 400, str(error), "invalid_request")
        except PermissionError as error:
            send_json_error(self, 403, str(error), "forbidden")
        except BlockingIOError as error:
            send_json_error(self, 409, str(error), "busy")
        except (RuntimeError, OSError, TimeoutError) as error:
            send_json_error(self, 409, str(error), "action_error")

    def _proxy_unavailable(self, service_id: str, port: int, error: requests.RequestException) -> None:
        """Report a failed upstream call: a refused connection names the down service, anything else stays raw."""
        if isinstance(error, requests.ConnectionError):
            message = (
                f"{service_id} is not running (loopback port {port} refused the connection). "
                "Start it from the runtime controls."
            )
        else:
            message = f"Gateway upstream unavailable: {error}"
        send_json_error(self, 502, message, "bad_gateway")

    def _speech_model_refused(self, method: str, mount_path: str, body: bytes | None) -> bool:
        """True when an unauthenticated speech request names a model other than the selected practice one."""
        return (
            method == "POST"
            and mount_path.split("?", 1)[0] == "/v1/audio/speech"
            and not self._authorized()
            and practice_models.speech_names_other_model(body)
        )

    def _pump_practice(self, sock: socket.socket) -> None:
        """Copy one hosted workspace response to the real client socket until it closes."""
        try:
            while chunk := sock.recv(65536):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _practice_raw_request(self, method: str, mount_path: str, body: bytes) -> bytes:
        """Rebuild the request inside this process for the hosted workspace handler."""
        headers = [
            (key, value)
            for key, value in self.headers.raw_items()
            if key.lower() not in ("content-length", "connection")
        ]
        headers.append(("Connection", "close"))
        if body:
            headers.append(("Content-Length", str(len(body))))
        lines = [
            f"{method} {mount_path} {self.request_version}",
            *(f"{key}: {value}" for key, value in headers),
            "",
            "",
        ]
        return "\r\n".join(lines).encode("iso-8859-1") + body

    def _dispatch_practice(self, method: str, mount_path: str) -> None:
        """Serve one mounted speech request from the hosted workspace handler, in this process."""
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else b""
        if self._speech_model_refused(method, mount_path, body):
            send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        handler_fn = actions.practice_handler if self.seams.practice_handler is None else self.seams.practice_handler
        hosted = handler_fn()
        if hosted is None:
            send_json_error(self, 502, "practice is not running. Start it from the runtime controls.", "bad_gateway")
            return
        handler_class, dispatch_server = hosted
        raw = self._practice_raw_request(method, mount_path, body)
        client_sock, handler_sock = socket.socketpair()
        pump = threading.Thread(target=self._pump_practice, args=(client_sock,), daemon=True)
        pump.start()
        try:
            client_sock.sendall(raw)
            handler_class(handler_sock, ("127.0.0.1", 0), dispatch_server)
        except (BrokenPipeError, ConnectionResetError, OSError) as error:
            print(f"[workbench] practice dispatch failed: {error}", flush=True)
        finally:
            handler_sock.close()
            pump.join(timeout=30)
            client_sock.close()

    def _send_upstream_headers(self, upstream: requests.Response, service_id: str, port: int) -> None:
        """Send upstream headers, rewriting loopback redirects onto the gateway prefix."""
        self.send_response(upstream.status_code)
        for key, value in upstream.headers.items():
            lowered = key.lower()
            if lowered in ("transfer-encoding", "connection", "content-length"):
                continue
            if lowered == "location":
                value = value.replace(f"http://127.0.0.1:{port}", f"/gateway/{service_id}")
            self.send_header(key, value)
        self.end_headers()

    def _proxy(self, method: str, raw_path: str, query: str) -> None:
        """Forward one request to a loopback backend behind the gateway token gate.

        Chunked streaming passes through chunk by chunk so generation streams stay live. True
        WebSocket routes are not proxied. Redirects back to the loopback origin are rewritten
        onto the gateway prefix so a remote client never learns a 127.0.0.1 address.
        """
        service_id, _, tail = raw_path.removeprefix("/gateway/").partition("/")
        port = _gateway_port(service_id)
        if port is None:
            send_json_error(self, 404, f"Unknown gateway service: {service_id}", "not_found")
            return
        if "websocket" in self.headers.get("Upgrade", "").lower():
            send_json_error(self, 501, "WebSocket routes are not proxied", "not_implemented")
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else None
        headers = {
            key: self.headers[key] for key in ("Content-Type", "Accept", "Authorization") if self.headers.get(key)
        }
        url = f"http://127.0.0.1:{port}/{tail}" + (f"?{query}" if query else "")
        request_fn = requests.request if self.seams.request is None else self.seams.request
        try:
            upstream = request_fn(method, url, data=body, headers=headers, stream=True, timeout=120)
        except requests.RequestException as error:
            self._proxy_unavailable(service_id, port, error)
            return
        self._send_upstream_headers(upstream, service_id, port)
        try:
            for chunk in upstream.iter_content(chunk_size=8192):
                if chunk:
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            upstream.close()
        self.close_connection = True

    def _token_login(self) -> None:
        """Exchange a posted token for an HttpOnly cookie so top-level gateway navigation authenticates."""
        token = self._json_body().get("token")
        expected = self._token()
        if not isinstance(token, str) or not hmac.compare_digest(token.strip(), expected):
            send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Set-Cookie", f"wb_token={expected}; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def _token_logout(self) -> None:
        """Clear the browser's workbench cookie without needing a valid token."""
        self._json_body()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header(
            "Set-Cookie", "wb_token=; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax; HttpOnly"
        )
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def _speech_stage(self) -> None:
        body = self._json_body()
        if "order" in body:
            order = body.get("order")
            if not isinstance(order, list) or any(not isinstance(stage, str) for stage in order):
                raise ValueError("Expected an order list of stage strings")
            order_fn = (
                actions.practice_priority_order
                if self.seams.practice_priority_order is None
                else self.seams.practice_priority_order
            )
            payload = order_fn(order)
            send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")
            return
        stage = body.get("stage")
        if not isinstance(stage, str):
            raise ValueError("Expected a string stage field")
        if "mode" in body:
            mode = body.get("mode")
            if not isinstance(mode, str):
                raise ValueError("Expected a string mode field")
            stage_fn = actions.practice_stage if self.seams.practice_stage is None else self.seams.practice_stage
            payload = stage_fn(mode, stage)
        elif "priority" in body:
            priority = body.get("priority")
            if isinstance(priority, bool) or not isinstance(priority, int):
                raise ValueError("Expected an integer priority field")
            payload = actions.practice_stage_priority(priority, stage)
        else:
            raise ValueError("Expected a mode or priority field")
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")

    def _speech_combination(self) -> None:
        name = self._json_body().get("combination")
        if not isinstance(name, str):
            raise ValueError("Expected a string combination field")
        combination = (
            actions.practice_combination if self.seams.practice_combination is None else self.seams.practice_combination
        )
        payload = combination(name)
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")

    def _speech_load_combination(self) -> None:
        name = self._json_body().get("combination")
        if not isinstance(name, str):
            raise ValueError("Expected a string combination field")
        load = (
            actions.practice_load_combination
            if self.seams.practice_load_combination is None
            else self.seams.practice_load_combination
        )
        payload = load(name)
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")

    def _speech_default(self) -> None:
        self._json_body()
        default_fn = actions.practice_default if self.seams.practice_default is None else self.seams.practice_default
        payload = default_fn()
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")

    def _harnesses_payload(self) -> dict[str, Any]:
        address = self.server.server_address
        if not isinstance(address, tuple):
            raise RuntimeError("Workbench server address is not a host/port pair")
        return harnesses.payload(
            bind_host=str(address[0]), workbench_port=int(address[1]), token=self._token(), lan_ip=_lan_ip()
        )

    def _dispatch(self, path: str) -> None:
        body = self._json_body()
        if path == "/api/harness":
            harness_id, action = body.get("harness"), body.get("action")
            if not isinstance(harness_id, str) or not isinstance(action, str):
                raise ValueError("Expected string harness and action fields")
            harnesses.apply_action(harness_id, action, self._token())
            payload: object = self._harnesses_payload()
        elif path == "/api/start-many":
            services = body.get("services")
            if not isinstance(services, list) or not services or not all(isinstance(s, str) for s in services):
                raise ValueError("Expected a non-empty services list")
            start_many = actions.start_many if self.seams.start_many is None else self.seams.start_many
            payload = start_many(services)
        else:
            service_id, action = body.get("service"), body.get("action")
            if not isinstance(service_id, str) or not isinstance(action, str):
                raise ValueError("Expected string service and action fields")
            stage, model = body.get("stage"), body.get("model")
            if stage is not None and not isinstance(stage, str):
                raise ValueError("Expected a string stage field")
            if model is not None and not isinstance(model, str):
                raise ValueError("Expected a string model field")
            payload = actions.perform(service_id, action, stage=stage, model=model)
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")

    def _bounded_body(self, max_bytes: int) -> bytes:
        """One bounded POST body read, refused when cross-origin, after draining the body."""
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0 or length > max_bytes:
            self.close_connection = True
            raise ValueError(f"Request body must be 1 to {max_bytes} bytes")
        raw = self.rfile.read(length)
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            raise PermissionError("Cross-origin actions are refused")
        return raw

    def _set_memory_unit(self) -> None:
        """Persist the global memory unit choice used by the shell and every Python formatter."""
        body = self._json_body(MAX_ACTION_BYTES)
        unit = body.get("unit")
        if not isinstance(unit, str):
            raise ValueError("Expected a string unit field")
        setter = memory_units.set_memory_unit if self.seams.memory_unit is None else self.seams.memory_unit
        chosen = setter(unit)
        payload = {"unit": chosen}
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")

    def _image_file_info(self) -> None:
        """Read generation metadata from one uploaded image, bounded and same-origin like JSON actions."""
        payload = output_images.image_file_details(self._bounded_body(output_images.MAX_IMAGE_UPLOAD_BYTES))
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")

    def _generate_image(self) -> None:
        """Forward one generation request to the sdcpp proxy, which validates and saves the output."""
        body = self._json_body(output_images.MAX_IMAGE_UPLOAD_BYTES * 2)
        body["_skip_save"] = True
        model = body.get("model")
        if isinstance(model, str) and model in base_cfg.SDCPP_PROFILES:
            select = actions.select_sdcpp_profile if self.seams.image_profile is None else self.seams.image_profile
            select(model)
        port = api.SERVICE_ENDPOINTS["sdcpp"].port
        request_fn = requests.request if self.seams.request is None else self.seams.request
        try:
            upstream = request_fn(
                "POST",
                f"http://127.0.0.1:{port}/v1/images/generations",
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                timeout=300,
            )
        except requests.RequestException as error:
            self._proxy_unavailable("sdcpp", port, error)
            return
        if upstream.status_code != 200:
            send_bytes(self, upstream.status_code, upstream.content, "application/json")
            return
        try:
            payload = json.loads(upstream.content)
            data = payload.get("data") if isinstance(payload, dict) else None
            item = data[0] if isinstance(data, list) and data else None
            encoded = item.get("b64_json") if isinstance(item, dict) else None
            if not isinstance(encoded, str):
                raise ValueError("missing b64_json")
            save_image = output_images.save_workbench_image if self.seams.save_image is None else self.seams.save_image
            payload["saved_path"] = save_image(base64.b64decode(encoded), str(body.get("model") or ""))
        except (ValueError, TypeError) as error:
            send_json_error(self, 502, f"proxy returned no readable image data: {error}", "bad_gateway")
            return
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")

    def _json_body(self, max_bytes: int = MAX_ACTION_BYTES) -> dict[str, Any]:
        """the body is left unread, so do not reuse this connection.

        drain the body before any check: a kept-alive socket with unread data
          aborts the connection and the caller never reads the refusal
        a browser sends Origin on a cross-site POST. Refuse anything that is not this page
        """
        raw = self._bounded_body(max_bytes)
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise ValueError("Expected application/json")
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        return body

    def _query_payload(self, path: str, query: str) -> object:
        if path == "/api/log-tail":
            values = parse_qs(query)
            relative = values.get("path", [""])[0]
            lines = int(values.get("lines", [str(DEFAULT_TAIL)])[0])
            return {"path": relative, "text": api.log_tail(relative, min(max(lines, 1), 2000))}
        if path == "/api/runs":
            selected = _runs_query(query)
            return api.recent_runs(view=selected.view, content=selected.content or None, media=selected.media or None)
        if path == "/api/output-images":
            folder = parse_qs(query).get("folder", [""])[0]
            return output_images.output_images(folder)
        relative = parse_qs(query).get("path", [""])[0]
        return output_images.output_image_details(relative)

    def _status_payload(self) -> object:
        address = self.server.server_address
        if isinstance(address, tuple):
            bind_host, port = str(address[0]), int(address[1])
        else:
            bind_host, port = base_cfg.WORKBENCH.host, base_cfg.WORKBENCH.port
        status_payload = api.status()
        raw_workbench = status_payload.get("workbench")
        workbench: dict[str, object] = {}
        if isinstance(raw_workbench, dict):
            workbench.update(raw_workbench)
        workbench["host"] = bind_host
        workbench.update(harnesses.lan_state(bind_host, port, _lan_ip()))
        return {**status_payload, "workbench": workbench}

    def _api(self, path: str, query: str) -> None:
        try:
            if path == "/api/harnesses":
                payload: object = self._harnesses_payload()
            elif path == "/api/status":
                payload = self._status_payload()
            elif path in QUERY_ROUTES:
                payload = self._query_payload(path, query)
            elif path == "/api/output-image":
                relative = parse_qs(query).get("path", [""])[0]
                target = output_images.output_image_file(relative)
                content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                self._send_conditional(target.read_bytes(), content_type, "private, no-store")
                return
            else:
                handler = API_ROUTES.get(path)
                if handler is None:
                    send_json_error(self, 404, f"Unknown API route: {path}", "not_found")
                    return
                payload = handler()
            body = json.dumps(payload).encode("utf-8")
            self._send_conditional(body, "application/json", "private, no-store")
        except FileNotFoundError:
            send_json_error(self, 404, "File not found", "not_found")
        except (OSError, ValueError) as error:
            send_json_error(self, 400, str(error), "invalid_request")

    def log_message(self, format: str, *args: object) -> None:
        print(f"[workbench] {format % args}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=base_cfg.WORKBENCH.host)
    parser.add_argument("--port", type=int, default=base_cfg.WORKBENCH.port)
    parser.add_argument("--no-browser", action="store_true", help="serve without opening the page")
    args = parser.parse_args(argv)
    try:
        server = ExclusiveThreadingHTTPServer((args.host, args.port), WorkbenchHandler)
    except OSError as error:
        print(f"[FAIL] workbench could not bind {args.host}:{args.port}: {error}")
        return 1
    url = f"http://{args.host}:{args.port}/"
    print(f"[workbench] {url}", flush=True)
    _workbench_token()
    gateway = harnesses.start_gateways(args.host, _workbench_token, args.port)
    if args.host not in LOOPBACK:
        source = "WORKBENCH_TOKEN env" if _workbench_token_env() else f"token in {ENV_FILE}"
        print(f"[workbench] LAN link: http://{_lan_ip()}:{args.port}/ (token from {source})", flush=True)
    threading.Thread(target=actions.autostart_practice, name="speech-workspace", daemon=True).start()
    threading.Thread(target=actions.autostart_local_listeners, name="local-listeners", daemon=True).start()
    if not args.no_browser:
        open_browser(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[workbench] stopping", flush=True)
    finally:
        actions.stop_local_listeners()
        gateway.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
