"""Local workbench HTTP server: dashboard, actions, and the loopback gateway for phone access."""

import argparse
import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import socket
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

import requests

from scripts.config import project_config as project_cfg
from scripts.launchers import launcher_config as cfg
from scripts.launchers.proxy_util import ExclusiveThreadingHTTPServer, send_bytes, send_json_error
from scripts.launchers.runtime.browser import open_browser
from scripts.launchers.workbench import actions, api

UI_DIR = Path(__file__).resolve().parent / "ui"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
ENV_FILE = project_cfg.DATA_DIR / ".env"


def _workbench_token() -> str:
    """The LAN access token: `WORKBENCH_TOKEN` env wins, else the value in the env file under DATA_DIR."""
    env = os.environ.get("WORKBENCH_TOKEN", "")
    if env:
        return env
    text = ENV_FILE.read_text(encoding="utf-8", errors="replace") if ENV_FILE.is_file() else ""
    for line in text.splitlines():
        if line.startswith("WORKBENCH_TOKEN="):
            value = line.split("=", 1)[1].strip().strip("\"'")
            if value:
                return value
    token = secrets.token_urlsafe(32)
    with ENV_FILE.open("a", encoding="utf-8") as stream:
        if text and not text.endswith("\n"):
            stream.write("\n")
        stream.write(f"WORKBENCH_TOKEN={token}\n")
    return token


def _gateway_port(service_id: str) -> int | None:
    """Loopback port behind the gateway for one service, or None when the service is unknown."""
    endpoint = api.SERVICE_ENDPOINTS.get(service_id)
    if endpoint is None:
        return None
    if service_id in ("koboldcpp", "practice") and endpoint.internal_port is not None:
        return endpoint.internal_port
    return endpoint.port


LOGIN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>AI Workbench</title></head>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#11151c;color:#e9edf4;font:16px system-ui,sans-serif">
<form id="f" style="display:grid;gap:12px;width:min(88vw,340px)">
<h1 style="font-size:22px;margin:0">AI Workbench</h1>
<label>Token <input id="t" type="password" autocomplete="current-password" style="width:100%;min-height:44px;margin-top:6px;padding:10px;border-radius:7px;border:1px solid #364354;background:#151c26;color:#e9edf4;font:inherit"></label>
<button style="min-height:44px;border-radius:7px;border:1px solid #364354;background:#265f9e;color:#e9edf4;font:inherit">Unlock</button>
<p id="err" style="color:#ff8585;margin:0"></p>
</form>
<script>
document.getElementById('f').addEventListener('submit', async (event) => {
  event.preventDefault()
  const token = document.getElementById('t').value.trim()
  const response = await fetch('/api/token', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }) })
  if (response.ok) {
    try { localStorage.setItem('workbench-token', token) } catch {}
    location.reload()
  } else {
    document.getElementById('err').textContent = 'Wrong token.'
  }
})
</script>
</body></html>
"""


def _lan_ip() -> str:
    """This machine's primary LAN address for the startup line, or the hostname fallback."""
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return socket.gethostname()


DEFAULT_TAIL = 200
MAX_ACTION_BYTES = 4096
API_ROUTES: dict[str, Callable[[], object]] = {
    "/api/health": lambda: {"ok": True},
    "/api/status": api.status,
    "/api/models": api.model_rows,
    "/api/services": api.service_rows,
    "/api/actions": actions.snapshot,
    "/api/runs": api.recent_runs,
    "/api/logs": api.log_rows,
}


class WorkbenchHandler(BaseHTTPRequestHandler):
    """Serve the dashboard shell and its read-only API."""

    def _authorized(self) -> bool:
        """Loopback binds need no token. Any other bind requires the workbench token."""
        bound_host = cast(tuple[str, int], self.server.server_address)[0]
        if bound_host in LOOPBACK:
            return True
        header = self.headers.get("X-Workbench-Token", "").strip()
        cookie = next(
            (
                part.strip().split("=", 1)[1].strip()
                for part in self.headers.get("Cookie", "").split(";")
                if part.strip().startswith("wb_token=")
            ),
            "",
        )
        return hmac.compare_digest(header or cookie, _workbench_token())

    def _send_conditional(self, body: bytes, content_type: str, cache_control: str) -> None:
        """Send body with a strong ETag, or an empty 304 when the caller's copy still matches."""
        etag = '"' + hashlib.sha256(body).hexdigest() + '"'
        headers = {"ETag": etag, "Cache-Control": cache_control}
        if self.headers.get("If-None-Match") == etag:
            send_bytes(self, 304, b"", None, headers=headers)
        else:
            send_bytes(self, 200, body, content_type, headers=headers)

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path.startswith("/api/"):
            if parsed.path != "/api/health" and not self._authorized():
                send_json_error(self, 401, "Workbench token required", "unauthorized")
                return
            self._api(parsed.path, parsed.query)
            return
        if parsed.path.startswith("/gateway/"):
            if not self._authorized():
                send_json_error(self, 401, "Workbench token required", "unauthorized")
                return
            self._proxy("GET", parsed.path, parsed.query)
            return
        if not self._authorized():
            if parsed.path in ("/", "/index.html"):
                send_bytes(self, 200, LOGIN_HTML.encode("utf-8"), "text/html; charset=utf-8")
            else:
                send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        target = _asset_path(parsed.path)
        if target is None:
            send_bytes(self, 404, b"Not found", "text/plain; charset=utf-8")
            return
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self._send_conditional(target.read_bytes(), content_type, "private, max-age=0, must-revalidate")

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path.startswith("/gateway/"):
            if not self._authorized():
                send_json_error(self, 401, "Workbench token required", "unauthorized")
                return
            self._proxy("POST", parsed.path, parsed.query)
            return
        if parsed.path == "/api/token":
            self._guarded(self._token_login)
            return
        if parsed.path not in ("/api/action", "/api/start-many"):
            send_json_error(self, 404, f"Unknown API route: {parsed.path}", "not_found")
            return
        if not self._authorized():
            send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        self._guarded(lambda: self._dispatch(parsed.path))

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
                "Start it from the Services tab."
            )
        else:
            message = f"Gateway upstream unavailable: {error}"
        send_json_error(self, 502, message, "bad_gateway")

    def _proxy(self, method: str, raw_path: str, query: str) -> None:
        """Forward one request to a loopback backend behind the gateway token gate.

        Chunked streaming passes through chunk by chunk so generation streams stay live. True
        WebSocket routes are not proxied. Redirects back to the loopback origin are rewritten
        onto the gateway prefix so a phone never learns a 127.0.0.1 address.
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
        try:
            upstream = requests.request(method, url, data=body, headers=headers, stream=True, timeout=120)
        except requests.RequestException as error:
            self._proxy_unavailable(service_id, port, error)
            return
        self.send_response(upstream.status_code)
        for key, value in upstream.headers.items():
            lowered = key.lower()
            if lowered in ("transfer-encoding", "connection", "content-length"):
                continue
            if lowered == "location":
                value = value.replace(f"http://127.0.0.1:{port}", f"/gateway/{service_id}")
            self.send_header(key, value)
        self.end_headers()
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
        if not isinstance(token, str) or not hmac.compare_digest(token.strip(), _workbench_token()):
            send_json_error(self, 401, "Workbench token required", "unauthorized")
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header(
            "Set-Cookie", f"wb_token={_workbench_token()}; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly"
        )
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def _dispatch(self, path: str) -> None:
        body = self._json_body()
        if path == "/api/start-many":
            services = body.get("services")
            if not isinstance(services, list) or not services or not all(isinstance(s, str) for s in services):
                raise ValueError("Expected a non-empty services list")
            payload = actions.start_many(services)
        else:
            service_id, action = body.get("service"), body.get("action")
            if not isinstance(service_id, str) or not isinstance(action, str):
                raise ValueError("Expected string service and action fields")
            payload = actions.perform(service_id, action)
        send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")

    def _json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0 or length > MAX_ACTION_BYTES:
            # the body is left unread, so do not reuse this connection
            self.close_connection = True
            raise ValueError(f"Action payload must be 1 to {MAX_ACTION_BYTES} bytes")
        # drain the body before any check: a kept-alive socket with unread data
        #   aborts the connection and the caller never reads the refusal
        raw = self.rfile.read(length)
        # a browser sends Origin on a cross-site POST. Refuse anything that is not this page
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            raise PermissionError("Cross-origin actions are refused")
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise ValueError("Expected application/json")
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        return cast(dict[str, Any], body)

    def _api(self, path: str, query: str) -> None:
        try:
            if path == "/api/log-tail":
                values = parse_qs(query)
                relative = values.get("path", [""])[0]
                lines = int(values.get("lines", [str(DEFAULT_TAIL)])[0])
                payload: object = {"path": relative, "text": api.log_tail(relative, min(max(lines, 1), 2000))}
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


def _asset_path(request_path: str) -> Path | None:
    relative = request_path.lstrip("/") or "index.html"
    target = (UI_DIR / relative).resolve()
    if not target.is_relative_to(UI_DIR.resolve()) or not target.is_file():
        return None
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=cfg.WORKBENCH.host)
    parser.add_argument("--port", type=int, default=cfg.WORKBENCH.port)
    parser.add_argument("--no-browser", action="store_true", help="serve without opening the page")
    args = parser.parse_args(argv)
    try:
        server = ExclusiveThreadingHTTPServer((args.host, args.port), WorkbenchHandler)
    except OSError as error:
        print(f"[FAIL] workbench could not bind {args.host}:{args.port}: {error}")
        return 1
    url = f"http://{args.host}:{args.port}/"
    print(f"[workbench] {url}", flush=True)
    if args.host not in LOOPBACK:
        _workbench_token()
        source = "WORKBENCH_TOKEN env" if os.environ.get("WORKBENCH_TOKEN") else f"token in {ENV_FILE}"
        print(f"[workbench] LAN phone link: http://{_lan_ip()}:{args.port}/ (token from {source})", flush=True)
    if not args.no_browser:
        open_browser(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[workbench] stopping", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
