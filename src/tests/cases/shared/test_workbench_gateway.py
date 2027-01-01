"""Workbench harness gateway and upstream proxy contracts."""

import json
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler
from typing import Any
from unittest import mock

import requests

from src.launchers.workbench import server
from src.launchers.workbench.harness import harnesses
from src.tests.cases.shared.test_workbench_server import _handler as _handler


class _EchoUpstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen: list[dict[str, Any]] = []

    def log_message(self, format: str, *args: object) -> None:
        return None

    def do_GET(self) -> None:
        self.seen.append({"path": self.path, "headers": {key.lower(): value for key, value in self.headers.items()}})
        body = json.dumps({"ok": True}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _SlowStreamUpstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        return None

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", "12")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(b"first\n")
        self.wfile.flush()
        time.sleep(0.5)
        self.wfile.write(b"seven\n")
        self.wfile.flush()
        self.close_connection = True


class _WebSocketUpstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        return None

    def do_GET(self) -> None:
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.end_headers()
        self.connection.sendall(b"hello")
        self.connection.sendall(b"echo:" + self.connection.recv(64))


class HarnessGatewayTests(unittest.TestCase):
    def test_workbench_freehand_keeps_a_long_idle_window(self):
        env = harnesses._freehand_environment()
        self.assertEqual(env.get("FREEHAND_WEB_IDLE_S"), str(harnesses.FREEHAND_WEB_IDLE_SECONDS))
        self.assertGreater(harnesses.FREEHAND_WEB_IDLE_SECONDS, 600)

    def _gateway(
        self, upstream_port: int, authorization: str = "", connect_timeout_s: float = 5.0
    ) -> tuple[harnesses.HarnessGateway, str]:
        harness = harnesses.HarnessWeb("demo", "Demo", 0, upstream_port, "test")
        gateway = harnesses.HarnessGateway(
            "127.0.0.1",
            lambda: "test-token",
            5099,
            harnesses=(harness,),
            upstream=lambda _harness, _token: (upstream_port, authorization),
            connect_timeout_s=connect_timeout_s,
        )
        gateway.start()
        return gateway, f"http://127.0.0.1:{gateway.servers['demo'].server_port}"

    def test_gateway_requires_the_workbench_token_for_remote_clients_and_forwards_upstream_credentials(self):
        upstream = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), _EchoUpstream)
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        gateway, base = self._gateway(upstream.server_port, "Bearer upstream-token")
        remote = mock.patch("src.launchers.workbench.harness.harness_gateway.is_loopback_address", return_value=False)
        try:
            with remote:
                page = requests.get(base + "/hello?x=1", headers={"Accept": "text/html"}, timeout=3)
                api_refused = requests.get(base + "/api/x", timeout=3)
                fixture_value = "test-token"
                headers = {"X-Workbench-Token": fixture_value, "Origin": base, "Referer": base + "/page"}
                allowed = requests.get(base + "/hello?x=1", headers=headers, timeout=3)
                login = requests.post(base + "/api/token", json={"token": fixture_value}, timeout=3)
                session = requests.Session()
                session.cookies.set("wb_token", fixture_value)
                with_cookie = session.get(base + "/again", timeout=3)
            loopback_open = requests.get(base + "/hello?x=1", timeout=3)
            self.assertEqual(page.status_code, 401)
            self.assertIn("Workbench token", page.text)
            self.assertEqual(api_refused.status_code, 401)
            self.assertEqual(allowed.status_code, 200)
            seen = _EchoUpstream.seen[0]
            self.assertEqual(seen["path"], "/hello?x=1")
            self.assertEqual(seen["headers"]["host"], f"127.0.0.1:{upstream.server_port}")
            self.assertEqual(seen["headers"]["origin"], f"http://127.0.0.1:{upstream.server_port}")
            self.assertEqual(seen["headers"]["authorization"], "Bearer upstream-token")
            self.assertTrue(seen["headers"]["referer"].startswith(f"http://127.0.0.1:{upstream.server_port}/page"))
            self.assertNotIn("x-workbench-token", seen["headers"])
            self.assertIn("wb_token=", login.headers.get("Set-Cookie", ""))
            self.assertEqual(with_cookie.status_code, 200)
            self.assertEqual(loopback_open.status_code, 200)
        finally:
            gateway.stop()
            upstream.shutdown()
            upstream.server_close()
            thread.join(timeout=2)

    def test_gateway_keeps_quiet_streaming_connections_open(self):
        upstream = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), _SlowStreamUpstream)
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        gateway, base = self._gateway(upstream.server_port, connect_timeout_s=0.2)
        try:
            response = requests.get(base + "/stream", headers={"X-Workbench-Token": "test-token"}, timeout=5)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.text, "first\nseven\n")
        finally:
            gateway.stop()
            upstream.shutdown()
            upstream.server_close()
            thread.join(timeout=2)

    def test_gateway_tunnels_a_websocket_upgrade(self):
        upstream = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), _WebSocketUpstream)
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        gateway, base = self._gateway(upstream.server_port)
        try:
            port = int(base.rsplit(":", 1)[1])
            client = socket.create_connection(("127.0.0.1", port), timeout=5)
            try:
                handshake = (
                    "GET /ws HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{port}\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                    "Sec-WebSocket-Version: 13\r\n"
                    "X-Workbench-Token: test-token\r\n\r\n"
                )
                client.sendall(handshake.encode("ascii"))
                data = b""
                while b"\r\n\r\n" not in data:
                    data += client.recv(4096)
                head, _, buffered = data.partition(b"\r\n\r\n")
                self.assertIn(b" 101 ", head.split(b"\r\n", 1)[0])
                self.assertIn(b"connection: upgrade", head.lower())
                self.assertIn(b"upgrade: websocket", head.lower())
                self.assertNotIn(b"connection: close", head.lower())
                payload = buffered
                while len(payload) < len(b"hello"):
                    payload += client.recv(1024)
                self.assertEqual(payload, b"hello")
                client.sendall(b"ping")
                echo = b""
                while len(echo) < len(b"echo:ping"):
                    echo += client.recv(1024)
                self.assertEqual(echo, b"echo:ping")
            finally:
                client.close()
        finally:
            gateway.stop()
            upstream.shutdown()
            upstream.server_close()
            thread.join(timeout=2)

    def test_harness_actions_reject_inactive_and_unknown_actions(self):
        with self.assertRaisesRegex(ValueError, "Unknown harness: opencode"):
            harnesses.apply_action("opencode", "start-local", "test-token")
        with self.assertRaisesRegex(ValueError, "Unknown harness: paseo"):
            harnesses.apply_action("paseo", "start-local", "test-token")
        with self.assertRaisesRegex(ValueError, "Unknown harness: goose"):
            harnesses.apply_action("goose", "start-local", "test-token")
        with self.assertRaisesRegex(ValueError, "Unknown harness action"):
            harnesses.apply_action("codex", "bogus", "test-token")
        with self.assertRaisesRegex(ValueError, "codex is not running"):
            harnesses.apply_action("codex", "restart", "test-token")

    def test_harnesses_route_lists_web_and_terminal_harnesses(self):
        httpd = server.ExclusiveThreadingHTTPServer(
            ("127.0.0.1", 0), _handler(server.ServerSeams(token=lambda: "test-token"))
        )
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            token = {"X-Workbench-Token": "test-token"}
            refused = requests.get(base + "/api/harnesses", timeout=3)
            allowed = requests.get(base + "/api/harnesses", headers=token, timeout=3)
            bad_action = requests.post(
                base + "/api/harness", json={"harness": "missing", "action": "start"}, headers=token, timeout=3
            )
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(refused.status_code, 200)
        self.assertEqual(allowed.status_code, 200)
        payload = allowed.json()
        rows = {row["id"]: row for row in payload["harnesses"]}
        self.assertFalse(payload["lan_bound"])
        self.assertEqual(rows["freehand"]["gateway_port"], 5100)
        self.assertEqual(payload["defaults"], {"local": "oppi", "nonlocal": "freehand"})
        self.assertEqual(rows["oppi"]["default_routes"], ["local"])
        self.assertEqual(rows["freehand"]["default_routes"], ["nonlocal"])
        self.assertNotIn("opencode", rows)
        self.assertNotIn("paseo", rows)
        self.assertTrue(rows["pi"]["browser"])
        self.assertEqual(rows["pi"]["gateway_port"], 5102)
        self.assertTrue(rows["oppi"]["browser"])
        self.assertEqual(rows["oppi"]["gateway_port"], 5103)
        self.assertNotIn("goose", rows)
        self.assertFalse(rows["codex"]["browser"])
        for harness_id in ("freehand", "pi", "oppi", "codex"):
            self.assertEqual(rows[harness_id]["actions"][:2], ["start-local", "start-nonlocal"])
        self.assertEqual(bad_action.status_code, 400)
