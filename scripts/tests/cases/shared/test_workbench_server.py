"""Workbench server contracts: hosted practice, shell, token gates and routes."""

import contextlib
import json
import os
import socket
import threading
import time
import unittest
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

import requests

from scripts.config.shared import memory_units
from scripts.launchers.workbench import auth, endpoints, evidence_view, harnesses, routes, server
from scripts.shared.platform import api as platform_api


def _handler(seams: server.ServerSeams | None = None) -> type[server.WorkbenchHandler]:
    return type(
        "TestWorkbenchHandler", (server.WorkbenchHandler,), {"seams": server.ServerSeams() if seams is None else seams}
    )


class WorkbenchServerTests(unittest.TestCase):
    def test_lan_ip_uses_the_local_override(self):
        with mock.patch.dict(os.environ, {"WORKBENCH_LAN_IP": "lan-host"}):
            self.assertEqual(auth.lan_ip(), "lan-host")

    def test_lan_ip_skips_a_loopback_hostname_address(self):
        with (
            mock.patch("scripts.launchers.workbench.auth.env_value", return_value=""),
            mock.patch("socket.gethostbyname", return_value="127.0.1.1"),
            mock.patch("scripts.launchers.workbench.auth.routed_lan_ip", return_value="192.0.2.50"),
        ):
            self.assertEqual(auth.lan_ip(), "192.0.2.50")

    def test_server_reuses_an_address_when_allowed(self):
        from scripts.launchers import proxy_util

        self.assertEqual(
            proxy_util.ExclusiveThreadingHTTPServer.allow_reuse_address, platform_api.allow_reuse_address()
        )

    def test_loopback_address_helper_matches_loopback_and_ipv4_mapped(self):
        from scripts.launchers import proxy_util

        self.assertTrue(proxy_util.is_loopback_address("127.0.0.1"))
        self.assertTrue(proxy_util.is_loopback_address("127.0.1.1"))
        self.assertTrue(proxy_util.is_loopback_address("::1"))
        self.assertTrue(proxy_util.is_loopback_address("::ffff:127.0.0.1"))
        self.assertFalse(proxy_util.is_loopback_address("172.16.1.110"))
        self.assertFalse(proxy_util.is_loopback_address("not-an-ip"))

    def test_lan_ip_keeps_the_hostname_address_off_loopback(self):
        with (
            mock.patch("scripts.launchers.workbench.auth.env_value", return_value=""),
            mock.patch("socket.gethostbyname", return_value="192.0.2.20"),
            mock.patch("scripts.launchers.workbench.auth.routed_lan_ip", return_value="192.0.2.50"),
        ):
            self.assertEqual(auth.lan_ip(), "192.0.2.20")

    @contextlib.contextmanager
    def _serve(self, seams: server.ServerSeams | None = None, host: str = "127.0.0.1") -> Iterator[str]:
        httpd = server.ExclusiveThreadingHTTPServer((host, 0), _handler(seams))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://{host}:{httpd.server_port}"
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)

    def test_runs_query_parses_content_and_media_filters(self):
        self.assertEqual(
            routes.runs_query("content=benchmarks,tests&media=images"),
            routes.RunsQuery(content=("benchmarks", "tests"), media=("images",)),
        )

    def test_practice_mount_covers_native_ui_assets(self):
        self.assertEqual(server.practice_mount("/manifest.webmanifest"), "/manifest.webmanifest")
        self.assertEqual(server.practice_mount("/?ui=llama"), "/?ui=llama")
        self.assertEqual(server.practice_mount("/props"), "/props")
        self.assertEqual(server.practice_mount("/slots"), "/slots")
        self.assertEqual(server.practice_mount("/language-practice"), "/language-practice")
        self.assertEqual(server.practice_mount("/speech-views.js"), "/speech-views.js")
        self.assertEqual(server.practice_mount("/shared/browser/pcm_audio.js"), "/shared/browser/pcm_audio.js")
        self.assertIsNone(server.practice_mount("/app.js"))
        self.assertIsNone(server.practice_mount("/api/status"))

    def test_asset_path_stays_inside_the_ui_folder(self):
        self.assertIsNotNone(server.asset_path("/"))
        self.assertIsNone(server.asset_path("/../api.py"))
        self.assertIsNone(server.asset_path("/missing.js"))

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
        with self._serve(seams) as base:
            response = requests.post(
                base + "/v1/chat/completions",
                json={"messages": []},
                headers={"X-Workbench-Token": "test-token"},
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "data: one\n\ndata: two\n\n")

    def test_every_tab_data_endpoint_returns_json(self):
        endpoints = (
            "/api/ui",
            "/api/status",
            "/api/models",
            "/api/vram-measurements",
            "/api/llm-test-data",
            "/api/engines",
            "/api/services",
            "/api/actions",
            "/api/runs",
            "/api/logs",
            "/api/docs",
            "/api/review",
            "/api/memory-consumers",
            "/api/speech-models",
            "/api/speech-lifecycle",
        )
        headers = {"X-Workbench-Token": "test-token"}
        heavy = {
            "/api/status": lambda: {"gpu": None, "ram": None, "services": [], "models": {"total": 0, "installed": 0}},
            "/api/models": lambda: [],
            "/api/llm-test-data": lambda: [],
            "/api/engines": lambda: {"gpu": "RX 7800 XT", "groups": [], "engines": []},
            "/api/review": lambda: {"totals": {}, "by_type": [], "by_section": [], "by_area": []},
            "/api/sub-usage": lambda: {"providers": []},
            "/api/memory-consumers": lambda: {"ram": None, "vram": {}, "processes": []},
        }
        with (
            mock.patch("scripts.launchers.launch_util.listening_pids_by_port", return_value={}),
            mock.patch.dict(server.API_ROUTES, heavy),
        ):
            for path in endpoints:
                with self.subTest(path=path):
                    if path == "/api/logs":
                        with self._serve(server.ServerSeams(token=lambda: "test-token")) as base:
                            response = requests.get(base + path, headers=headers, timeout=15)
                        self.assertEqual(response.status_code, 200)
                        self.assertIn("application/json", response.headers.get("Content-Type", ""))
                        response.json()
                    elif path == "/api/runs":
                        payload = evidence_view.recent_runs(limit=1)
                        self.assertIsInstance(payload, (dict, list))
                        json.dumps(payload)
                    else:
                        payload = server.API_ROUTES[path]()
                        self.assertIsInstance(payload, (dict, list))
                        json.dumps(payload)

    def test_the_server_serves_the_shell_and_health_without_a_token_on_loopback(self):
        with self._serve(server.ServerSeams(token=lambda: "test-token")) as base:
            page = requests.get(base + "/", timeout=2)
            allowed = requests.get(base + "/", headers={"X-Workbench-Token": "test-token"}, timeout=2)
            health = requests.get(base + "/api/health", timeout=2)
            allowed_health = requests.get(base + "/api/health", headers={"X-Workbench-Token": "test-token"}, timeout=2)
        self.assertEqual(page.status_code, 200)
        self.assertIn("AI Workbench", page.text)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"ok": True})
        self.assertEqual(allowed_health.status_code, 200)

    def test_conditional_requests_skip_unchanged_api_and_asset_bodies(self):
        with self._serve(server.ServerSeams(token=lambda: "test-token")) as base:
            token = {"X-Workbench-Token": "test-token"}
            health = requests.get(base + "/api/health", headers=token, timeout=2)
            health_again = requests.get(
                base + "/api/health", headers={**token, "If-None-Match": health.headers["ETag"]}, timeout=2
            )
            asset = requests.get(base + "/app.js", headers=token, timeout=2)
            asset_again = requests.get(
                base + "/app.js", headers={**token, "If-None-Match": asset.headers["ETag"]}, timeout=2
            )
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.headers.get("ETag"))
        self.assertEqual(health_again.status_code, 304)
        self.assertEqual(health_again.content, b"")
        self.assertEqual(asset.status_code, 200)
        self.assertTrue(asset.headers.get("ETag"))
        self.assertEqual(asset_again.status_code, 304)
        self.assertEqual(asset_again.content, b"")

    def test_docs_route_returns_markdown_inventory_without_a_token_on_loopback(self):
        with self._serve(server.ServerSeams(token=lambda: "test-token")) as base:
            allowed = requests.get(base + "/api/docs", timeout=2)
            with_token = requests.get(base + "/api/docs", headers={"X-Workbench-Token": "test-token"}, timeout=2)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(with_token.status_code, 200)
        payload = allowed.json()
        self.assertGreater(payload["summary"]["total"], 0)
        self.assertIn("README.md", {row["path"] for row in payload["documents"]})

    def test_the_action_route_refuses_bad_input_and_foreign_origins(self):
        with self._serve(server.ServerSeams(token=lambda: "test-token")) as base:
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
        self.assertEqual(unknown.status_code, 400)
        self.assertEqual(foreign.status_code, 403)
        self.assertEqual(wrong_type.status_code, 400)
        self.assertEqual(listed.status_code, 200)
        self.assertIsInstance(listed.json(), list)

    def test_a_lan_bind_refuses_requests_without_the_token(self):
        lan_ip = socket.gethostbyname(socket.gethostname())
        remote = mock.patch("scripts.launchers.workbench.server.is_loopback_address", return_value=False)
        with remote, self._serve(server.ServerSeams(token=lambda: "test-token"), lan_ip) as base:
            refused = requests.get(base + "/api/actions", timeout=2)
            refused_ui = requests.get(base + "/api/ui", timeout=2)
            refused_post = requests.post(base + "/api/start-many", json={"services": ["sdcpp"]}, timeout=2)
            allowed = requests.get(base + "/api/actions", headers={"X-Workbench-Token": "test-token"}, timeout=2)
            allowed_ui = requests.get(base + "/api/ui", headers={"X-Workbench-Token": "test-token"}, timeout=2)
            refused_health = requests.get(base + "/api/health", timeout=2)
            health = requests.get(base + "/api/health", headers={"X-Workbench-Token": "test-token"}, timeout=2)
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
        with self._serve(seams) as base:
            token = {"X-Workbench-Token": "test-token"}
            response = requests.get(base + "/gateway/sdcpp/v1/models?x=1", headers=token, timeout=2)
            missing = requests.get(base + "/gateway/nope/x", headers=token, timeout=2)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "alpha-beta")
        called_url = requests_made[0][1]
        self.assertEqual(called_url, f"http://127.0.0.1:{endpoints.SERVICE_ENDPOINTS['sdcpp'].port}/v1/models?x=1")
        self.assertEqual(missing.status_code, 404)

    def test_gateway_down_upstream_reports_the_service_not_running(self):
        seams = server.ServerSeams(token=lambda: "test-token")
        with self._serve(seams) as base:
            response = requests.get(base + "/practice/models", headers={"X-Workbench-Token": "test-token"}, timeout=2)
        self.assertEqual(response.status_code, 502)
        self.assertIn("practice is not running", response.text)
        self.assertIn("runtime controls", response.text)

    def test_a_lan_bind_gates_the_data_and_exchanges_the_token_for_a_cookie(self):
        """sd.cpp is not running in the test, so the gateway reaches the loopback backend and reports 502."""
        lan_ip = socket.gethostbyname(socket.gethostname())
        good = "test-token"
        bad = "nope"

        def request(*_args: object, **_kwargs: object) -> object:
            raise requests.ConnectionError("down")

        seams = server.ServerSeams(token=lambda: good, request=cast(Any, request))
        remote = mock.patch("scripts.launchers.workbench.server.is_loopback_address", return_value=False)
        with remote, self._serve(seams, lan_ip) as base:
            shell = requests.get(base + "/", timeout=2)
            asset = requests.get(base + "/app.js", timeout=2)
            cookie = {"Cookie": "wb_token=test-token"}
            shell_allowed = requests.get(base + "/", headers=cookie, timeout=2)
            asset_allowed = requests.get(base + "/app.js", headers=cookie, timeout=2)
            wrong = requests.post(base + "/api/token", json={"token": bad}, timeout=2)
            login = requests.post(base + "/api/token", json={"token": good}, timeout=2)
            cleared = requests.post(base + "/api/token/clear", json={}, timeout=2)
            gateway = requests.get(base + "/gateway/sdcpp/v1/models", headers=cookie, timeout=2)
            gateway_prompt = requests.get(base + "/gateway/sdcpp/v1/models", headers={"Accept": "text/html"}, timeout=2)
            gateway_json = requests.get(base + "/gateway/sdcpp/v1/models", timeout=2)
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
        self.assertEqual(gateway_prompt.status_code, 401)
        self.assertIn("Workbench token (WORKBENCH_TOKEN on the PC):", gateway_prompt.text)
        self.assertNotIn('"unauthorized"', gateway_prompt.text)
        self.assertEqual(gateway_json.status_code, 401)
        self.assertIn('"unauthorized"', gateway_json.text)

    def test_speech_use_is_public_but_the_shell_and_speech_management_are_token_gated(self):
        """No workspace is hosted in this test: public speech routes reach dispatch and report not running.

        management routes refuse first, and nothing
        is proxied over a socket.
        """
        from scripts.launchers.speech.asr.shared import practice_models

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
        remote = mock.patch("scripts.launchers.workbench.server.is_loopback_address", return_value=False)
        with remote, self._serve(seams, lan_ip) as base:
            shell = requests.get(base + "/", timeout=2)
            page = requests.get(base + "/language-practice", timeout=2)
            test_page = requests.get(base + "/fullstacktest/", timeout=2)
            models = requests.get(base + "/practice/models", timeout=2)
            named = requests.post(base + "/v1/audio/speech", json={"model": "some-other-model"}, timeout=2)
            selected = requests.post(
                base + "/v1/audio/speech", json={"model": practice_models.tts_spec()["id"]}, timeout=2
            )
            other_service = requests.get(base + "/gateway/sdcpp/v1/models", timeout=2)
        self.assertEqual(shell.status_code, 401)
        self.assertNotIn("AI Workbench", shell.text)
        self.assertEqual(page.status_code, 200)
        self.assertIn("<html", page.text)
        self.assertEqual(test_page.status_code, 401)
        self.assertEqual(models.status_code, 401)
        self.assertEqual(named.status_code, 401)
        self.assertEqual(selected.status_code, 502)
        self.assertEqual(other_service.status_code, 401)
        self.assertEqual(proxied, [])

    def test_modelsettings_routes_are_token_gated_on_a_lan_bind(self):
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
        remote = mock.patch("scripts.launchers.workbench.server.is_loopback_address", return_value=False)
        with remote, self._serve(seams, lan_ip) as base:
            refused_models = requests.get(base + "/api/speech-models", timeout=2)
            refused_stage = requests.post(
                base + "/api/speech-stage", json={"stage": "tts", "mode": "preload"}, timeout=2
            )
            refused_combination = requests.post(
                base + "/api/speech-combination", json={"combination": "llm-tts"}, timeout=2
            )
            refused_load_combination = requests.post(
                base + "/api/speech-load-combination", json={"combination": "llm-tts"}, timeout=2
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
                json={"order": ["videogen", "image", "asr", "tts", "llm"]},
                headers={"Cookie": "wb_token=test-token"},
                timeout=2,
            )
            allowed_combination = requests.post(
                base + "/api/speech-combination",
                json={"combination": "llm-tts"},
                headers={"Cookie": "wb_token=test-token"},
                timeout=2,
            )
            allowed_load_combination = requests.post(
                base + "/api/speech-load-combination",
                json={"combination": "llm-tts"},
                headers={"Cookie": "wb_token=test-token"},
                timeout=2,
            )
            allowed_default = requests.post(
                base + "/api/speech-default", json={}, headers={"Cookie": "wb_token=test-token"}, timeout=2
            )
        self.assertEqual(refused_models.status_code, 401)
        self.assertEqual(refused_stage.status_code, 401)
        self.assertEqual(refused_combination.status_code, 401)
        self.assertEqual(refused_load_combination.status_code, 401)
        self.assertEqual(refused_default.status_code, 401)
        self.assertEqual(stage_calls, [("preload", "tts")])
        self.assertEqual(priority_calls, [["videogen", "image", "asr", "tts", "llm"]])
        self.assertEqual(combination_calls, ["llm-tts"])
        self.assertEqual(load_calls, ["llm-tts"])
        self.assertEqual(default_calls, [True])
        self.assertEqual(allowed_stage.status_code, 200)
        self.assertEqual(allowed_priority.status_code, 200)
        self.assertEqual(allowed_combination.status_code, 200)
        self.assertEqual(allowed_load_combination.status_code, 200)
        self.assertEqual(allowed_default.status_code, 200)

    def test_loopback_serves_the_workbench_without_a_token(self):
        good = "test-token"
        with self._serve(server.ServerSeams(token=lambda: good)) as base:
            open_status = requests.get(base + "/api/status", timeout=2)
            open_health = requests.get(base + "/api/health", timeout=2)
            allowed = requests.get(base + "/api/health", headers={"X-Workbench-Token": good}, timeout=2)
            practice = requests.get(base + "/language-practice", timeout=2)
            stylesheet = requests.get(base + "/speech.css", timeout=2)
            browser_module = requests.get(base + "/shared/browser/pcm_audio.js", timeout=2)
            models = requests.get(base + "/practice/models", timeout=2)
            test_page = requests.get(base + "/fullstacktest/", timeout=2)
            comparison = requests.get(base + "/comparison.js", timeout=2)
            allowed_test = requests.get(base + "/fullstacktest/", headers={"X-Workbench-Token": good}, timeout=2)
            views_js = requests.get(base + "/speech-views.js", timeout=2)
            allowed_comparison = requests.get(base + "/comparison.js", headers={"X-Workbench-Token": good}, timeout=2)
            login = requests.post(base + "/api/token", json={"token": good}, timeout=2)
            cleared = requests.post(base + "/api/token/clear", json={}, timeout=2)
            after_clear = requests.get(base + "/api/health", timeout=2)
        self.assertEqual(open_status.status_code, 200)
        self.assertEqual(open_health.status_code, 200)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(practice.status_code, 200)
        self.assertIn("/speech-views.js", practice.text)
        self.assertEqual(stylesheet.status_code, 200)
        self.assertIn("width:", stylesheet.text)
        self.assertEqual(browser_module.status_code, 200)
        self.assertIn("PcmAudio", browser_module.text)
        self.assertEqual(models.status_code, 502)
        self.assertEqual(test_page.status_code, 200)
        self.assertEqual(comparison.status_code, 200)
        self.assertEqual(allowed_test.status_code, 200)
        self.assertIn("/speech-views.js", allowed_test.text)
        self.assertEqual(views_js.status_code, 200)
        self.assertIn("Language-Practice", views_js.text)
        self.assertIn("Compare-TTS", views_js.text)
        self.assertEqual(allowed_comparison.status_code, 200)
        self.assertEqual(login.status_code, 200)
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(after_clear.status_code, 200)

    def test_start_many_route_starts_the_named_services(self):
        calls: list[list[str]] = []

        def start_many(services: list[str]) -> dict[str, object]:
            calls.append(services)
            return {"results": [{"id": "sdcpp"}]}

        seams = server.ServerSeams(token=lambda: "test-token", start_many=cast(Any, start_many))
        with self._serve(seams) as base:
            token = {"X-Workbench-Token": "test-token"}
            started = requests.post(base + "/api/start-many", json={"services": ["sdcpp"]}, headers=token, timeout=2)
            bad = requests.post(base + "/api/start-many", json={"services": "sdcpp"}, headers=token, timeout=2)
        self.assertEqual(started.status_code, 200)
        self.assertEqual(calls, [["sdcpp"]])
        self.assertEqual(bad.status_code, 400)

    def test_memory_unit_route_is_open_on_loopback_and_validates_the_choice(self):
        received: list[str] = []

        def set_unit(unit: str) -> str:
            chosen = memory_units.MemoryUnit(unit).value
            received.append(chosen)
            return chosen

        seams = server.ServerSeams(token=lambda: "test-token", memory_unit=set_unit)
        token = {"X-Workbench-Token": "test-token"}
        with self._serve(seams) as base:
            open_call = requests.post(base + "/api/memory-unit", json={"unit": "GB"}, timeout=2)
            allowed = requests.post(base + "/api/memory-unit", json={"unit": "GB"}, headers=token, timeout=2)
            invalid = requests.post(base + "/api/memory-unit", json={"unit": "TB"}, headers=token, timeout=2)
        self.assertEqual(open_call.status_code, 200)
        self.assertEqual(open_call.json(), {"unit": "GB"})
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.json(), {"unit": "GB"})
        self.assertEqual(received, ["GB", "GB"])
        self.assertEqual(invalid.status_code, 400)

    def test_sub_usage_route_is_open_on_loopback_and_lists_providers(self):
        payload = {"providers": [{"id": "openrouter", "label": "OpenRouter", "percent": 50.9}]}
        seams = server.ServerSeams(token=lambda: "test-token")
        token = {"X-Workbench-Token": "test-token"}
        patch = mock.patch.dict(server.API_ROUTES, {"/api/sub-usage": lambda: payload})
        with patch, self._serve(seams) as base:
            open_call = requests.get(base + "/api/sub-usage", timeout=2)
            allowed = requests.get(base + "/api/sub-usage", headers=token, timeout=2)
        self.assertEqual(open_call.status_code, 200)
        self.assertEqual(open_call.json(), payload)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.json(), payload)

    def test_generate_image_selects_the_requested_profile_before_forwarding(self):
        profiles: list[str] = []
        calls: list[tuple[str, str, dict[str, object]]] = []

        def request(method: str, url: str, **kwargs: object) -> object:
            raw = kwargs["data"]
            calls.append((method, url, json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))))
            return SimpleNamespace(status_code=200, content=json.dumps({"data": [{"b64_json": "QUJD"}]}).encode())

        seams = server.ServerSeams(
            token=lambda: "test-token",
            request=cast(Any, request),
            image_profile=profiles.append,
            save_image=lambda _data, model: f"my-images/{model}.webp",
        )
        with self._serve(seams) as base:
            response = requests.post(
                base + "/api/generate-image",
                json={"model": "z-image-turbo-q4", "prompt": "a cube"},
                headers={"X-Workbench-Token": "test-token"},
                timeout=2,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["saved_path"], "my-images/z-image-turbo-q4.webp")
        self.assertEqual(profiles, ["z-image-turbo-q4"])
        self.assertEqual(calls[0][0], "POST")
        self.assertTrue(calls[0][1].endswith("/v1/images/generations"))
        self.assertEqual(calls[0][2]["model"], "z-image-turbo-q4")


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
        remote = mock.patch("scripts.launchers.workbench.harness_gateway.is_loopback_address", return_value=False)
        try:
            with remote:
                page = requests.get(base + "/hello?x=1", headers={"Accept": "text/html"}, timeout=3)
                api_refused = requests.get(base + "/api/x", timeout=3)
                headers = {"X-Workbench-Token": "test-token", "Origin": base, "Referer": base + "/page"}
                allowed = requests.get(base + "/hello?x=1", headers=headers, timeout=3)
                login = requests.post(base + "/api/token", json={"token": "test-token"}, timeout=3)
                session = requests.Session()
                session.cookies.set("wb_token", "test-token")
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
