"""Local workbench HTTP server: read-only dashboard and static assets."""

import argparse
import json
import mimetypes
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

from scripts.launchers import launcher_config as cfg
from scripts.launchers.proxy_util import ExclusiveThreadingHTTPServer, send_bytes, send_json_error
from scripts.launchers.runtime.browser import open_browser
from scripts.launchers.workbench import actions, api

UI_DIR = Path(__file__).resolve().parent / "ui"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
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

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path.startswith("/api/"):
            self._api(parsed.path, parsed.query)
            return
        target = _asset_path(parsed.path)
        if target is None:
            send_bytes(self, 404, b"Not found", "text/plain; charset=utf-8")
            return
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        send_bytes(self, 200, target.read_bytes(), content_type)

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path not in ("/api/action", "/api/start-many"):
            send_json_error(self, 404, f"Unknown API route: {parsed.path}", "not_found")
            return
        try:
            self._dispatch(parsed.path)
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
            send_bytes(self, 200, json.dumps(payload).encode("utf-8"), "application/json")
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
    if args.host not in LOOPBACK:
        print(f"[FAIL] workbench is loopback-only; refusing host {args.host}")
        return 2
    try:
        server = ExclusiveThreadingHTTPServer((args.host, args.port), WorkbenchHandler)
    except OSError as error:
        print(f"[FAIL] workbench could not bind {args.host}:{args.port}: {error}")
        return 1
    url = f"http://{args.host}:{args.port}/"
    print(f"[workbench] {url}", flush=True)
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
