"""Token-gated LAN gateways for harness browser interfaces.

Each harness web server binds loopback only. A gateway port on the workbench bind host requires the
workbench token and injects upstream credentials, so a phone signs in once and opens harness links.
"""

import atexit
import base64
import contextlib
import hmac
import json
import os
import select
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_clients
from scripts.launchers import launch_util
from scripts.launchers.coding_agent import opencode as opencode_launcher
from scripts.launchers.proxy_util import ExclusiveThreadingHTTPServer, request_token, send_bytes, send_json_error

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
OPENCODE_PORT = 8766
PASEO_PORT = 6767
MAX_BODY_BYTES = 64 * 1024 * 1024

LOGIN_PAGE = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title></title>'
    b"<style>html,body{margin:0;min-height:100%;background:#11151c}</style></head><body><script>"
    b"(async()=>{const token=(prompt('Workbench token (WORKBENCH_TOKEN on the PC):')??'').trim();"
    b"if(!token)return;const login=await fetch('/api/token',{method:'POST',"
    b"headers:{'Content-Type':'application/json'},body:JSON.stringify({token})}).catch(()=>null);"
    b"if(!login||!login.ok)return;try{localStorage.setItem('workbench-token',token)}catch(_){}"
    b"location.reload()})();</script></body></html>"
)


@dataclass(frozen=True)
class HarnessWeb:
    """One harness browser interface behind a token-gated gateway port."""

    id: str
    label: str
    gateway_port: int
    upstream_port: int | None
    note: str
    startable: bool = True


WEB_HARNESSES: tuple[HarnessWeb, ...] = (
    HarnessWeb("freehand", "FreeHand", 5100, None, "freehand web background server"),
    HarnessWeb("opencode", "OpenCode", 5101, OPENCODE_PORT, "opencode serve on 127.0.0.1"),
    HarnessWeb("paseo", "Paseo", 5102, PASEO_PORT, "Paseo daemon web UI on 127.0.0.1"),
)

NO_WEB_HARNESSES: tuple[tuple[str, str, str, str], ...] = (
    ("pi", "Pi", "Terminal / ACP", "Pi TUI; ACP for editors"),
    ("oppi", "Oppi", "Terminal / ACP", "Pi TUI with the Oppi extension"),
    ("goose", "Goose", "Terminal / ACP", "CLI sessions; goose serve exposes ACP"),
    ("codex", "Codex", "Terminal / app", "CLI, desktop app and remote-control pairing"),
)

_PROCESSES: dict[str, subprocess.Popen[Any]] = {}
_LOCK = threading.RLock()


def _log_path(name: str) -> Path:
    folder = project_cfg.TEMP_ROOT / "workbench"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / name


def _freehand_environment() -> dict[str, str]:
    home = agent_clients.FREEHAND_CLIENT.home
    root = home.parent
    for folder in (home, root / "appdata", root / "localappdata"):
        folder.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "FREEHAND_HOME": str(home),
            "APPDATA": str(root / "appdata"),
            "LOCALAPPDATA": str(root / "localappdata"),
            "PYTHONIOENCODING": "utf-8",
            "PATH": os.pathsep.join(
                [str(project_cfg.VENV_PYTHON.parent), str(project_cfg.TOOL_BIN_DIR), env.get("PATH", "")]
            ),
        }
    )
    return env


def _freehand_state() -> tuple[int, str] | None:
    path = agent_clients.FREEHAND_CLIENT.home / "web.json"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict):
        return None
    url, token = state.get("url"), state.get("token")
    if not isinstance(url, str) or not isinstance(token, str):
        return None
    port = urlsplit(url).port
    return None if port is None else (port, token)


def _freehand_upstream() -> tuple[int, str] | None:
    state = _freehand_state()
    if state is not None and launch_util.port_listening(state[0]):
        return state
    return None


def _start_freehand() -> None:
    with _LOCK:
        if _freehand_upstream() is not None:
            return
        result = subprocess.run(
            [str(agent_clients.FREEHAND_CLIENT.cli), "web", "--background", "--json"],
            cwd=str(project_cfg.BASE_DIR),
            env=_freehand_environment(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        if result.returncode != 0:
            lines = (result.stderr or result.stdout or "").strip().splitlines()
            raise RuntimeError(f"FreeHand web failed to start: {lines[-1] if lines else 'no output'}")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if _freehand_upstream() is not None:
                return
            time.sleep(0.1)
        raise RuntimeError("FreeHand web started but its loopback address did not answer")


def _opencode_environment(token: str) -> dict[str, str]:
    root = opencode_launcher.ROOT
    for sub in ("config", "data", "state", "cache", "temp", "bin", "localappdata", "desktop/appdata"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    env = opencode_launcher.launch_environment()
    env["OPENCODE_SERVER_PASSWORD"] = token
    return env


def _start_opencode(token: str) -> None:
    with _LOCK:
        if launch_util.port_listening(OPENCODE_PORT):
            return
        exe = project_cfg.component("coding_agent/opencode").framework_dir / project_cfg.exe_name("opencode-cli")
        log = _log_path("opencode-web.log")
        with log.open("ab") as stream:
            process = subprocess.Popen(
                [str(exe), "serve", "--hostname", "127.0.0.1", "--port", str(OPENCODE_PORT)],
                cwd=str(project_cfg.BASE_DIR),
                env=_opencode_environment(token),
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"OpenCode web exited with status {process.returncode}; see {log}")
            if launch_util.port_listening(OPENCODE_PORT):
                _PROCESSES["opencode"] = process
                return
            time.sleep(0.1)
        launch_util.kill_process_tree(process.pid)
        raise RuntimeError(f"OpenCode web did not listen on 127.0.0.1:{OPENCODE_PORT} in time; see {log}")


def _stop_opencode() -> None:
    with _LOCK:
        process = _PROCESSES.pop("opencode", None)
        if process is None:
            raise ValueError("OpenCode web was not started by the workbench")
        if process.poll() is None:
            launch_util.kill_process_tree(process.pid)
            process.wait(timeout=10)


def _start_paseo() -> None:
    with _LOCK:
        if launch_util.port_listening(PASEO_PORT):
            return
        result = subprocess.run(
            [sys.executable, "-m", "scripts.launchers.coding_agent.paseo", "daemon", "start"],
            cwd=str(project_cfg.BASE_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
        if result.returncode != 0:
            lines = (result.stderr or result.stdout or "").strip().splitlines()
            raise RuntimeError(f"Paseo daemon failed to start: {lines[-1] if lines else 'no output'}")
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if launch_util.port_listening(PASEO_PORT):
                return
            time.sleep(0.2)
        raise RuntimeError(f"Paseo daemon did not listen on 127.0.0.1:{PASEO_PORT}")


def _stop_owned_at_exit() -> None:
    for process in list(_PROCESSES.values()):
        if process.poll() is None:
            with contextlib.suppress(OSError):
                launch_util.kill_process_tree(process.pid)


atexit.register(_stop_owned_at_exit)


def apply_action(harness_id: str, action: str, token: str) -> None:
    """Start or stop one harness web interface on behalf of the workbench."""
    if action not in ("start", "stop"):
        raise ValueError("Unknown harness action")
    if harness_id == "freehand":
        if action == "stop":
            raise ValueError("FreeHand web is not stopped by the workbench")
        _start_freehand()
    elif harness_id == "opencode":
        if action == "stop":
            _stop_opencode()
        else:
            _start_opencode(token)
    elif harness_id == "paseo":
        if action == "stop":
            raise ValueError("Paseo daemon is not stopped by the workbench")
        _start_paseo()
    else:
        raise ValueError(f"Unknown harness: {harness_id}")


def _payload_row(harness: HarnessWeb, token: str) -> dict[str, Any]:
    managed = harness.id == "opencode" and harness.id in _PROCESSES and _PROCESSES[harness.id].poll() is None
    if harness.id == "freehand":
        listening = _freehand_upstream() is not None
    else:
        listening = bool(harness.upstream_port and launch_util.port_listening(harness.upstream_port))
    actions: list[str] = []
    if listening and managed:
        actions = ["stop"]
    elif harness.startable and not listening:
        actions = ["start"]
    path = "/?password=" + quote(token, safe="") if harness.id == "opencode" else "/"
    return {
        "id": harness.id,
        "label": harness.label,
        "interface": "Web UI",
        "note": harness.note,
        "browser": True,
        "gateway_port": harness.gateway_port,
        "upstream_port": harness.upstream_port,
        "listening": listening,
        "managed": managed,
        "actions": actions,
        "path": path,
    }


def payload(bind_host: str, workbench_port: int, token: str, lan_ip: str) -> dict[str, Any]:
    """Every harness, its browser link data and the workbench token used by the gateways."""
    rows = [_payload_row(harness, token) for harness in WEB_HARNESSES]
    for harness_id, label, interface, note in NO_WEB_HARNESSES:
        rows.append(
            {"id": harness_id, "label": label, "interface": interface, "note": note, "browser": False, "actions": []}
        )
    return {
        "bind_host": bind_host,
        "lan_bound": bind_host not in LOOPBACK,
        "lan_ip": lan_ip,
        "workbench_port": workbench_port,
        "harnesses": rows,
    }


def _upstream(harness: HarnessWeb, token: str) -> tuple[int, str] | None:
    if harness.id == "freehand":
        state = _freehand_upstream()
        return None if state is None else (state[0], f"Bearer {state[1]}")
    if harness.id == "opencode":
        if not launch_util.port_listening(OPENCODE_PORT):
            return None
        basic = base64.b64encode(f"opencode:{token}".encode()).decode()
        return OPENCODE_PORT, f"Basic {basic}"
    if harness.id == "paseo":
        return (PASEO_PORT, "") if launch_util.port_listening(PASEO_PORT) else None
    return None


class HarnessGatewayHandler(BaseHTTPRequestHandler):
    """One harness gateway connection: workbench token check, then a transparent forward."""

    protocol_version = "HTTP/1.1"
    gateway: ClassVar["HarnessGateway"]
    harness: ClassVar[HarnessWeb]

    def log_message(self, format: str, *args: object) -> None:
        return None

    def _authorized(self) -> bool:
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
            upstream = socket.create_connection(("127.0.0.1", port), timeout=5)
        except OSError as error:
            send_json_error(self, 502, f"{self.harness.label} web is not reachable: {error}", "bad_gateway")
            return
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
            if upgrade and b" 101 " in head.split(b"\r\n", 1)[0]:
                self.wfile.write(head + b"\r\n\r\n" + rest)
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

    def _response_head(self, head: bytes, port: int) -> bytes:
        lines = head.decode("iso-8859-1").split("\r\n")
        output = [lines[0]]
        for line in lines[1:]:
            lower = line.lower()
            if lower.startswith(("connection:", "keep-alive:")):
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
        upstream: Callable[[HarnessWeb, str], tuple[int, str] | None] | None = None,
    ) -> None:
        self.host = host
        self.token = token
        self.workbench_port = workbench_port
        self.harnesses = harnesses
        self.upstream = upstream or _upstream
        self.servers: dict[str, ExclusiveThreadingHTTPServer] = {}
        self.threads: dict[str, threading.Thread] = {}

    def start(self) -> None:
        for harness in self.harnesses:
            handler = type(
                f"HarnessGatewayHandler_{harness.id}", (HarnessGatewayHandler,), {"gateway": self, "harness": harness}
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


def start_gateways(host: str, token: Callable[[], str], workbench_port: int) -> HarnessGateway:
    """Start every harness gateway listener and return the handle for shutdown."""
    gateway = HarnessGateway(host, token, workbench_port)
    gateway.start()
    return gateway
