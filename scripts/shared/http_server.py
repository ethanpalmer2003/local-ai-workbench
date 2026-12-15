"""HTTP and media fixtures shared by mocked and live workflow checks."""

import contextlib
import json
import threading
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

JsonBody = dict[str, object]


class QuietLog:
    """Suppress the default per-request line, for a handler whose caller prints its own summary."""

    def log_message(self, format: str, *args: object) -> None:
        """Drop the access log entry. One owner for the silence instead of a copy per handler."""


def request(
    url: str, payload: JsonBody | bytes | None = None, method: str | None = None, timeout: float = 5
) -> tuple[int, bytes, str]:
    body = json.dumps(payload).encode("utf-8") if isinstance(payload, dict) else payload
    response = requests.request(
        method or ("POST" if payload is not None else "GET"),
        url,
        data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer smoke-test"},
        timeout=timeout,
    )
    return response.status_code, response.content, response.headers.get("Content-Type", "")


@contextlib.contextmanager
def _server(handler: type[BaseHTTPRequestHandler]) -> Generator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=3)
        if thread.is_alive():
            raise RuntimeError("fixture HTTP server did not stop")
