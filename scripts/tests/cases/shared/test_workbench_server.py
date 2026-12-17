"""Workbench server contracts: hosted practice, shell, token gates and routes."""

import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler
from types import SimpleNamespace
from typing import Any, cast

import requests

from scripts.launchers.workbench import api, server


def _handler(seams: server.ServerSeams | None = None) -> type[server.WorkbenchHandler]:
    return type(
        "TestWorkbenchHandler", (server.WorkbenchHandler,), {"seams": server.ServerSeams() if seams is None else seams}
    )


class WorkbenchServerTests(unittest.TestCase):
    def test_practice_mount_covers_native_ui_assets(self):
        self.assertEqual(server._practice_mount("/manifest.webmanifest"), "/manifest.webmanifest")
        self.assertEqual(server._practice_mount("/?ui=llama"), "/?ui=llama")
        self.assertEqual(server._practice_mount("/props"), "/props")
        self.assertEqual(server._practice_mount("/slots"), "/slots")
        self.assertIsNone(server._practice_mount("/app.js"))
        self.assertIsNone(server._practice_mount("/api/status"))

    def test_asset_path_stays_inside_the_ui_folder(self):
        self.assertIsNotNone(server._asset_path("/"))
        self.assertIsNone(server._asset_path("/../api.py"))
        self.assertIsNone(server._asset_path("/missing.js"))

    def test_hosted_practice_streams_chunked_responses_to_the_workbench_client(self):
        class StreamingHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for payload in (b"data: one\n\n", b"data: two\n\n"):
                    time.sleep(0.1)
                    self.wfile.write(b"%X\r\n%s\r\n" % (len(payload), payload))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

            def log_message(self, format: str, *args: object) -> None:
                return None

        seams = server.ServerSeams(
            token=lambda: "test-token", practice_handler=lambda: (StreamingHandler, SimpleNamespace())
        )
        httpd = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), _handler(seams))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            response = requests.post(
                base + "/gateway/practice/v1/chat/completions",
                json={"messages": []},
                headers={"X-Workbench-Token": "test-token"},
                timeout=5,
            )
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "data: one\n\ndata: two\n\n")

    def test_the_server_serves_the_shell_and_gates_health_with_the_token(self):
        httpd = server.ExclusiveThreadingHTTPServer(
            ("127.0.0.1", 0), _handler(server.ServerSeams(token=lambda: "test-token"))
        )
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            page = requests.get(base + "/", timeout=2)
            allowed = requests.get(base + "/", headers={"X-Workbench-Token": "test-token"}, timeout=2)
            refused = requests.get(base + "/api/health", timeout=2)
            health = requests.get(base + "/api/health", headers={"X-Workbench-Token": "test-token"}, timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(page.status_code, 401)
        self.assertNotIn("AI Workbench", page.text)
        self.assertIn("Workbench token", page.text)
        self.assertEqual(allowed.status_code, 200)
        self.assertIn("AI Workbench", allowed.text)
        self.assertEqual(refused.status_code, 401)
        self.assertEqual(health.json(), {"ok": True})

    def test_conditional_requests_skip_unchanged_api_and_asset_bodies(self):
        httpd = server.ExclusiveThreadingHTTPServer(
            ("127.0.0.1", 0), _handler(server.ServerSeams(token=lambda: "test-token"))
        )
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            token = {"X-Workbench-Token": "test-token"}
            health = requests.get(base + "/api/health", headers=token, timeout=2)
            health_again = requests.get(
                base + "/api/health", headers={**token, "If-None-Match": health.headers["ETag"]}, timeout=2
            )
            asset = requests.get(base + "/app.js", headers=token, timeout=2)
            asset_again = requests.get(
                base + "/app.js", headers={**token, "If-None-Match": asset.headers["ETag"]}, timeout=2
            )
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.headers.get("ETag"))
        self.assertEqual(health_again.status_code, 304)
        self.assertEqual(health_again.content, b"")
        self.assertEqual(asset.status_code, 200)
        self.assertTrue(asset.headers.get("ETag"))
        self.assertEqual(asset_again.status_code, 304)
        self.assertEqual(asset_again.content, b"")

    def test_the_action_route_refuses_bad_input_and_foreign_origins(self):
        httpd = server.ExclusiveThreadingHTTPServer(
            ("127.0.0.1", 0), _handler(server.ServerSeams(token=lambda: "test-token"))
        )
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            token = {"X-Workbench-Token": "test-token"}
            unknown = requests.post(
                base + "/api/action", json={"service": "nope", "action": "start"}, headers=token, timeout=2
            )
            foreign = requests.post(
                base + "/api/action",
                json={"service": "sdcpp", "action": "start"},
                headers={**token, "Origin": "http://evil.example"},
                timeout=2,
            )
            wrong_type = requests.post(base + "/api/action", data="service=sdcpp", headers=token, timeout=2)
            listed = requests.get(base + "/api/actions", headers=token, timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(unknown.status_code, 400)
        self.assertEqual(foreign.status_code, 403)
        self.assertEqual(wrong_type.status_code, 400)
        self.assertEqual(listed.status_code, 200)
        self.assertIsInstance(listed.json(), list)

    def test_a_lan_bind_refuses_requests_without_the_token(self):
        lan_ip = socket.gethostbyname(socket.gethostname())
        httpd = server.ExclusiveThreadingHTTPServer(
            (lan_ip, 0), _handler(server.ServerSeams(token=lambda: "test-token"))
        )
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://{lan_ip}:{httpd.server_port}"
            refused = requests.get(base + "/api/actions", timeout=2)
            refused_ui = requests.get(base + "/api/ui", timeout=2)
            refused_post = requests.post(base + "/api/start-many", json={"services": ["sdcpp"]}, timeout=2)
            allowed = requests.get(base + "/api/actions", headers={"X-Workbench-Token": "test-token"}, timeout=2)
            allowed_ui = requests.get(base + "/api/ui", headers={"X-Workbench-Token": "test-token"}, timeout=2)
            refused_health = requests.get(base + "/api/health", timeout=2)
            health = requests.get(base + "/api/health", headers={"X-Workbench-Token": "test-token"}, timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(refused.status_code, 401)
        self.assertEqual(refused_ui.status_code, 401)
        self.assertEqual(refused_post.status_code, 401)
        self.assertEqual(refused_health.status_code, 401)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed_ui.status_code, 200)
        self.assertIn("combinations", allowed_ui.json())
        self.assertEqual(health.status_code, 200)

    def test_gateway_proxies_to_the_loopback_backend(self):
        fake = SimpleNamespace(
            status_code=200,
            headers={"Content-Type": "text/plain"},
            iter_content=lambda chunk_size=8192: iter([b"alpha-", b"beta"]),
            close=lambda: None,
        )
        requests_made: list[tuple[str, str]] = []

        def request(method: str, url: str, **_kwargs: object) -> object:
            requests_made.append((method, url))
            return fake

        seams = server.ServerSeams(token=lambda: "test-token", request=cast(Any, request))
        httpd = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), _handler(seams))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            token = {"X-Workbench-Token": "test-token"}
            response = requests.get(base + "/gateway/sdcpp/v1/models?x=1", headers=token, timeout=2)
            missing = requests.get(base + "/gateway/nope/x", headers=token, timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "alpha-beta")
        called_url = requests_made[0][1]
        self.assertEqual(called_url, f"http://127.0.0.1:{api.SERVICE_ENDPOINTS['sdcpp'].port}/v1/models?x=1")
        self.assertEqual(missing.status_code, 404)

    def test_gateway_down_upstream_reports_the_service_not_running(self):
        httpd = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), _handler())
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            response = requests.get(base + "/gateway/practice/practice", timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(response.status_code, 502)
        self.assertIn("practice is not running", response.text)
        self.assertIn("Services tab", response.text)

    def test_a_lan_bind_gates_the_data_and_exchanges_the_token_for_a_cookie(self):
        """sd.cpp is not running in the test, so the gateway reaches the loopback backend and reports 502."""
        lan_ip = socket.gethostbyname(socket.gethostname())
        good = "test-token"
        bad = "nope"

        def request(*_args: object, **_kwargs: object) -> object:
            raise requests.ConnectionError("down")

        seams = server.ServerSeams(token=lambda: good, request=cast(Any, request))
        httpd = server.ExclusiveThreadingHTTPServer((lan_ip, 0), _handler(seams))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://{lan_ip}:{httpd.server_port}"
            shell = requests.get(base + "/", timeout=2)
            asset = requests.get(base + "/app.js", timeout=2)
            cookie = {"Cookie": "wb_token=test-token"}
            shell_allowed = requests.get(base + "/", headers=cookie, timeout=2)
            asset_allowed = requests.get(base + "/app.js", headers=cookie, timeout=2)
            wrong = requests.post(base + "/api/token", json={"token": bad}, timeout=2)
            login = requests.post(base + "/api/token", json={"token": good}, timeout=2)
            cleared = requests.post(base + "/api/token/clear", json={}, timeout=2)
            gateway = requests.get(base + "/gateway/sdcpp/v1/models", headers=cookie, timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(shell.status_code, 401)
        self.assertNotIn("AI Workbench", shell.text)
        self.assertEqual(asset.status_code, 401)
        self.assertEqual(shell_allowed.status_code, 200)
        self.assertIn("AI Workbench", shell_allowed.text)
        self.assertEqual(asset_allowed.status_code, 200)
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(login.status_code, 200)
        self.assertIn("wb_token=test-token", login.headers.get("Set-Cookie", ""))
        self.assertIn("HttpOnly", login.headers.get("Set-Cookie", ""))
        self.assertEqual(cleared.status_code, 200)
        self.assertIn("wb_token=;", cleared.headers.get("Set-Cookie", ""))
        self.assertIn("Max-Age=0", cleared.headers.get("Set-Cookie", ""))
        self.assertEqual(gateway.status_code, 502)

    def test_speech_use_is_public_but_the_shell_and_speech_management_are_token_gated(self):
        """No workspace is hosted in this test: public speech routes reach dispatch and report not running.

        management routes refuse first, and nothing
        is proxied over a socket.
        """
        from scripts.launchers.asr.shared import practice_models

        lan_ip = socket.gethostbyname(socket.gethostname())
        fake = SimpleNamespace(
            status_code=200,
            headers={"Content-Type": "text/plain"},
            iter_content=lambda chunk_size=8192: iter([b"alpha-", b"beta"]),
            close=lambda: None,
        )
        proxied: list[str] = []

        def request(_method: str, url: str, **_kwargs: object) -> object:
            proxied.append(url)
            return fake

        seams = server.ServerSeams(token=lambda: "test-token", request=cast(Any, request))
        httpd = server.ExclusiveThreadingHTTPServer((lan_ip, 0), _handler(seams))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://{lan_ip}:{httpd.server_port}"
            shell = requests.get(base + "/", timeout=2)
            page = requests.get(base + "/gateway/practice/practice", timeout=2)
            test_page = requests.get(base + "/gateway/practice/test/", timeout=2)
            models = requests.get(base + "/gateway/practice/practice/models", timeout=2)
            named = requests.post(
                base + "/gateway/practice/v1/audio/speech", json={"model": "some-other-model"}, timeout=2
            )
            selected = requests.post(
                base + "/gateway/practice/v1/audio/speech", json={"model": practice_models.tts_spec()["id"]}, timeout=2
            )
            other_service = requests.get(base + "/gateway/sdcpp/v1/models", timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(shell.status_code, 401)
        self.assertNotIn("AI Workbench", shell.text)
        self.assertEqual(page.status_code, 502)
        self.assertEqual(test_page.status_code, 401)
        self.assertEqual(models.status_code, 401)
        self.assertEqual(named.status_code, 401)
        self.assertEqual(selected.status_code, 502)
        self.assertEqual(other_service.status_code, 401)
        self.assertEqual(proxied, [])

    def test_speech_settings_routes_are_token_gated_on_a_lan_bind(self):
        lan_ip = socket.gethostbyname(socket.gethostname())
        stage_calls: list[tuple[str, str]] = []
        priority_calls: list[list[str]] = []
        combination_calls: list[str] = []
        load_calls: list[str] = []
        default_calls: list[bool] = []

        def stage(mode: str, name: str) -> dict[str, object]:
            stage_calls.append((mode, name))
            return {"loaded": True}

        def priority(order: list[str]) -> dict[str, object]:
            priority_calls.append(order)
            return {"loaded": True}

        def combination(name: str) -> dict[str, object]:
            combination_calls.append(name)
            return {"loaded": True}

        def load_combination(name: str) -> dict[str, object]:
            load_calls.append(name)
            return {"loaded": True}

        def default() -> dict[str, object]:
            default_calls.append(True)
            return {"loaded": True}

        seams = server.ServerSeams(
            token=lambda: "test-token",
            practice_stage=cast(Any, stage),
            practice_priority_order=cast(Any, priority),
            practice_combination=cast(Any, combination),
            practice_load_combination=cast(Any, load_combination),
            practice_default=cast(Any, default),
        )
        httpd = server.ExclusiveThreadingHTTPServer((lan_ip, 0), _handler(seams))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://{lan_ip}:{httpd.server_port}"
            refused_models = requests.get(base + "/api/speech-models", timeout=2)
            refused_stage = requests.post(
                base + "/api/speech-stage", json={"stage": "tts", "mode": "preload"}, timeout=2
            )
            refused_combination = requests.post(
                base + "/api/speech-combination", json={"combination": "llm_tts"}, timeout=2
            )
            refused_load_combination = requests.post(
                base + "/api/speech-load-combination", json={"combination": "llm_tts"}, timeout=2
            )
            refused_default = requests.post(base + "/api/speech-default", json={}, timeout=2)
            allowed_stage = requests.post(
                base + "/api/speech-stage",
                json={"stage": "tts", "mode": "preload"},
                headers={"Cookie": "wb_token=test-token"},
                timeout=2,
            )
            allowed_priority = requests.post(
                base + "/api/speech-stage",
                json={"order": ["video", "image", "asr", "tts", "llm"]},
                headers={"Cookie": "wb_token=test-token"},
                timeout=2,
            )
            allowed_combination = requests.post(
                base + "/api/speech-combination",
                json={"combination": "llm_tts"},
                headers={"Cookie": "wb_token=test-token"},
                timeout=2,
            )
            allowed_load_combination = requests.post(
                base + "/api/speech-load-combination",
                json={"combination": "llm_tts"},
                headers={"Cookie": "wb_token=test-token"},
                timeout=2,
            )
            allowed_default = requests.post(
                base + "/api/speech-default", json={}, headers={"Cookie": "wb_token=test-token"}, timeout=2
            )
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(refused_models.status_code, 401)
        self.assertEqual(refused_stage.status_code, 401)
        self.assertEqual(refused_combination.status_code, 401)
        self.assertEqual(refused_load_combination.status_code, 401)
        self.assertEqual(refused_default.status_code, 401)
        self.assertEqual(stage_calls, [("preload", "tts")])
        self.assertEqual(priority_calls, [["video", "image", "asr", "tts", "llm"]])
        self.assertEqual(combination_calls, ["llm_tts"])
        self.assertEqual(load_calls, ["llm_tts"])
        self.assertEqual(default_calls, [True])
        self.assertEqual(allowed_stage.status_code, 200)
        self.assertEqual(allowed_priority.status_code, 200)
        self.assertEqual(allowed_combination.status_code, 200)
        self.assertEqual(allowed_load_combination.status_code, 200)
        self.assertEqual(allowed_default.status_code, 200)

    def test_loopback_gates_the_workbench_and_keeps_only_practice_public(self):
        good = "test-token"
        httpd = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), _handler(server.ServerSeams(token=lambda: good)))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            refused = requests.get(base + "/api/status", timeout=2)
            refused_health = requests.get(base + "/api/health", timeout=2)
            allowed = requests.get(base + "/api/health", headers={"X-Workbench-Token": good}, timeout=2)
            practice = requests.get(base + "/practice", timeout=2)
            models = requests.get(base + "/practice/models", timeout=2)
            test_page = requests.get(base + "/test/", timeout=2)
            login = requests.post(base + "/api/token", json={"token": good}, timeout=2)
            cleared = requests.post(base + "/api/token/clear", json={}, timeout=2)
            after_clear = requests.get(base + "/api/health", timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(refused.status_code, 401)
        self.assertEqual(refused_health.status_code, 401)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(practice.status_code, 502)
        self.assertEqual(models.status_code, 401)
        self.assertEqual(test_page.status_code, 401)
        self.assertEqual(login.status_code, 200)
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(after_clear.status_code, 401)

    def test_start_many_route_starts_the_named_services(self):
        calls: list[list[str]] = []

        def start_many(services: list[str]) -> dict[str, object]:
            calls.append(services)
            return {"results": [{"id": "sdcpp"}]}

        seams = server.ServerSeams(token=lambda: "test-token", start_many=cast(Any, start_many))
        httpd = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), _handler(seams))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            token = {"X-Workbench-Token": "test-token"}
            started = requests.post(base + "/api/start-many", json={"services": ["sdcpp"]}, headers=token, timeout=2)
            bad = requests.post(base + "/api/start-many", json={"services": "sdcpp"}, headers=token, timeout=2)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
        self.assertEqual(started.status_code, 200)
        self.assertEqual(calls, [["sdcpp"]])
        self.assertEqual(bad.status_code, 400)
