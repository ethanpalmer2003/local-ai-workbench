"""Token-gated harness gateway listener and transparent forwarding handler."""

import hmac
import json
import select
import socket
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from typing import Any, ClassVar
from urllib.parse import urlsplit

from scripts.launchers.proxy_util import (
    ExclusiveThreadingHTTPServer,
    is_loopback_address,
    request_token,
    send_bytes,
    send_json_error,
)
from scripts.launchers.workbench.harness_defs import LOGIN_PAGE, WEB_HARNESSES, HarnessWeb

MAX_BODY_BYTES = 64 * 1024 * 1024


class _HarnessGatewayHandler(BaseHTTPRequestHandler):
    """One harness gateway connection: workbench token check, then a transparent forward."""

    protocol_version = "HTTP/1.1"
    gateway: ClassVar["HarnessGateway"]
    harness: ClassVar[HarnessWeb]

    def log_message(self, format: str, *args: object) -> None:
        return None

    def _authorized(self) -> bool:
        """This PC's loopback needs no token; remote clients need the workbench token."""
        if is_loopback_address(self.client_address[0]):
            return True
        return hmac.compare_digest(request_token(self.headers), self.gateway.token())

    def _json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0 or length > 4096:
            raise ValueError("Expected a small JSON body")
        body = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        return body

    def _login(self) -> None:
        try:
            token = self._json_body().get("token")
        except (ValueError, json.JSONDecodeError):
            send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        expected = self.gateway.token()
        if not isinstance(token, str) or not hmac.compare_digest(token.strip(), expected):
            send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        send_bytes(
            self,
            200,
            b'{"ok": true}',
            "application/json",
            headers={"Set-Cookie": f"wb_token={expected}; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly"},
        )

    def _request_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > MAX_BODY_BYTES:
            raise ValueError("Request body too large")
        return self.rfile.read(length) if length else b""

    def _handle(self) -> None:
        path = urlsplit(self.path).path
        if self.command == "POST" and path == "/api/token":
            self._login()
            return
        if not self._authorized():
            if self.command in ("GET", "HEAD") and "text/html" in self.headers.get("Accept", ""):
                send_bytes(self, 401, LOGIN_PAGE, "text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
            else:
                send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        self._forward()

    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def do_PUT(self) -> None:
        self._handle()

    def do_PATCH(self) -> None:
        self._handle()

    def do_DELETE(self) -> None:
        self._handle()

    def do_OPTIONS(self) -> None:
        self._handle()

    def do_HEAD(self) -> None:
        self._handle()

    def _request_head(self, port: int, body: bytes, authorization: str, upgrade: bool) -> bytes:
        origin = f"http://127.0.0.1:{port}"
        lines = [f"{self.command} {self.path} HTTP/1.1"]
        for key, value in self.headers.items():
            lower = key.lower()
            if lower in (
                "host",
                "connection",
                "content-length",
                "authorization",
                "origin",
                "referer",
                "upgrade",
                "x-workbench-token",
            ):
                continue
            lines.append(f"{key}: {value}")
        lines.append(f"Host: 127.0.0.1:{port}")
        if self.headers.get("Origin") is not None:
            lines.append(f"Origin: {origin}")
        referer = self.headers.get("Referer")
        if referer:
            parts = urlsplit(referer)
            lines.append(f"Referer: {origin}{parts.path}" + (f"?{parts.query}" if parts.query else ""))
        if authorization:
            lines.append(f"Authorization: {authorization}")
        if upgrade:
            lines.append(f"Connection: {self.headers.get('Connection') or 'Upgrade'}")
            lines.append(f"Upgrade: {self.headers.get('Upgrade') or 'websocket'}")
        else:
            lines.append("Connection: close")
        if body:
            lines.append(f"Content-Length: {len(body)}")
        return ("\r\n".join(lines) + "\r\n\r\n").encode("iso-8859-1") + body

    def _forward(self) -> None:
        upstream_spec = self.gateway.upstream(self.harness, self.gateway.token())
        if upstream_spec is None:
            send_json_error(
                self, 502, f"{self.harness.label} web is not running. Start it from the Harnesses tab.", "bad_gateway"
            )
            return
        port, authorization = upstream_spec
        body = self._request_body()
        upgrade = "websocket" in (self.headers.get("Upgrade") or "").lower()
        try:
            upstream = socket.create_connection(("127.0.0.1", port), timeout=self.gateway.connect_timeout_s)
        except OSError as error:
            send_json_error(self, 502, f"{self.harness.label} web is not reachable: {error}", "bad_gateway")
            return
        upstream.settimeout(None)
        try:
            upstream.sendall(self._request_head(port, body, authorization, upgrade))
            buffer = b""
            while b"\r\n\r\n" not in buffer:
                chunk = upstream.recv(65536)
                if not chunk:
                    break
                buffer += chunk
            head, separator, rest = buffer.partition(b"\r\n\r\n")
            if not separator:
                send_json_error(self, 502, f"{self.harness.label} web closed without a response", "bad_gateway")
                return
            switching = upgrade and b" 101 " in head.split(b"\r\n", 1)[0]
            if switching:
                self.wfile.write(self._response_head(head, port, keep_upgrade=True) + rest)
                self.wfile.flush()
                self._tunnel(upstream)
                return
            self.wfile.write(self._response_head(head, port) + rest)
            self.wfile.flush()
            while True:
                chunk = upstream.recv(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            upstream.close()
            self.close_connection = True

    def _response_head(self, head: bytes, port: int, *, keep_upgrade: bool = False) -> bytes:
        lines = head.decode("iso-8859-1").split("\r\n")
        output = [lines[0]]
        for line in lines[1:]:
            lower = line.lower()
            if not keep_upgrade and lower.startswith(("connection:", "keep-alive:")):
                continue
            if lower.startswith("location:"):
                value = line.split(":", 1)[1].strip()
                for origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                    if value.startswith(origin):
                        value = value[len(origin) :] or "/"
                        break
                output.append(f"Location: {value}")
                continue
            output.append(line)
        if not keep_upgrade:
            output.append("Connection: close")
        return "\r\n".join(output).encode("iso-8859-1") + b"\r\n\r\n"

    def _tunnel(self, upstream: socket.socket) -> None:
        peers = (self.connection, upstream)
        try:
            while True:
                readable, _, _ = select.select(peers, [], [])
                for sock in readable:
                    data = sock.recv(65536)
                    if not data:
                        return
                    (upstream if sock is self.connection else self.connection).sendall(data)
        except OSError:
            return
        finally:
            self.close_connection = True


class HarnessGateway:
    """The harness gateway listeners on the workbench bind host."""

    def __init__(
        self,
        host: str,
        token: Callable[[], str],
        workbench_port: int,
        harnesses: tuple[HarnessWeb, ...] = WEB_HARNESSES,
        *,
        upstream: Callable[[HarnessWeb, str], tuple[int, str] | None],
        connect_timeout_s: float = 5.0,
    ) -> None:
        self.host = host
        self.token = token
        self.workbench_port = workbench_port
        self.harnesses = harnesses
        self.upstream = upstream
        self.connect_timeout_s = connect_timeout_s
        self.servers: dict[str, ExclusiveThreadingHTTPServer] = {}
        self.threads: dict[str, threading.Thread] = {}

    def start(self) -> None:
        for harness in self.harnesses:
            handler = type(
                f"HarnessGatewayHandler_{harness.id}", (_HarnessGatewayHandler,), {"gateway": self, "harness": harness}
            )
            try:
                server = ExclusiveThreadingHTTPServer((self.host, harness.gateway_port), handler)
            except OSError as error:
                print(
                    f"[harness-gateway] {harness.label}: port {harness.gateway_port} unavailable ({error})", flush=True
                )
                continue
            thread = threading.Thread(target=server.serve_forever, name=f"harness-gateway-{harness.id}", daemon=True)
            thread.start()
            self.servers[harness.id] = server
            self.threads[harness.id] = thread

    def stop(self) -> None:
        for server in self.servers.values():
            server.shutdown()
            server.server_close()
        for thread in self.threads.values():
            thread.join(timeout=2)
