"""Local workbench HTTP server: read-only dashboard and static assets."""

import argparse
import json
import mimetypes
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from scripts.launchers import launcher_config as cfg
from scripts.launchers.proxy_util import ExclusiveThreadingHTTPServer, send_bytes, send_json_error
from scripts.launchers.runtime.browser import open_browser
from scripts.launchers.workbench import api

UI_DIR = Path(__file__).resolve().parent / "ui"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
DEFAULT_TAIL = 200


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

    def _api(self, path: str, query: str) -> None:
        try:
            if path == "/api/health":
                payload: object = {"ok": True}
            elif path == "/api/status":
                payload = api.status()
            elif path == "/api/models":
                payload = api.model_rows()
            elif path == "/api/services":
                payload = api.service_rows()
            elif path == "/api/runs":
                payload = api.recent_runs()
            elif path == "/api/logs":
                payload = api.log_rows()
            elif path == "/api/log-tail":
                values = parse_qs(query)
                relative = values.get("path", [""])[0]
                lines = int(values.get("lines", [str(DEFAULT_TAIL)])[0])
                payload = {"path": relative, "text": api.log_tail(relative, min(max(lines, 1), 2000))}
            else:
                send_json_error(self, 404, f"Unknown API route: {path}", "not_found")
                return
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
