"""The workbench dashboard reads existing owners and refuses paths outside its roots."""

import json
import os
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any, cast

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.launchers.asr.shared import stages as speech_stages
from scripts.launchers.workbench import actions, api, server


def _handler(seams: server.ServerSeams | None = None) -> type[server.WorkbenchHandler]:
    return type(
        "TestWorkbenchHandler", (server.WorkbenchHandler,), {"seams": server.ServerSeams() if seams is None else seams}
    )


class WorkbenchApiTests(unittest.TestCase):
    def test_models_report_install_and_category_order(self):
        with TemporaryDirectory() as folder:
            installed = Path(folder) / "active.gguf"
            installed.write_bytes(b"x" * 16)
            models = [
                SimpleNamespace(
                    label="z/active", group="z", category="llm-chat", path=installed, filename="active.gguf", notes=""
                ),
                SimpleNamespace(
                    label="a/missing",
                    group="a",
                    category="asr",
                    path=Path(folder) / "missing.gguf",
                    filename="missing.gguf",
                    notes="",
                ),
            ]
            rows = api.model_rows(models=models)
        self.assertEqual([row["id"] for row in rows], ["a/missing", "z/active"])
        self.assertTrue(rows[1]["installed"])
        self.assertEqual(rows[1]["size_bytes"], 16)
        self.assertIsNone(rows[0]["estimated_vram_mb"])
        self.assertIsNone(rows[0]["real_vram_mb"])
        self.assertIsNotNone(rows[1]["estimated_vram_mb"])
        self.assertIsNone(rows[1]["real_vram_mb"])
        self.assertFalse(rows[0]["modifier"])
        self.assertFalse(rows[1]["modifier"])
        self.assertFalse(rows[0]["installed"])
        self.assertNotIn("roles", rows[0])
        self.assertNotIn("in_use", rows[0])
        self.assertNotIn("group", rows[0])

    def test_models_sort_by_category_then_framework(self):
        def model(label, group, category):
            return SimpleNamespace(label=label, group=group, category=category, path=Path("x"), filename="x", notes="")

        models = [
            model("audiocpp/tts-one", "audiocpp", "tts-multilingual"),
            model("audiocpp/asr-one", "audiocpp", "asr"),
            model("zeta/llm-one", "zeta", "llm-coding"),
        ]
        rows = api.model_rows(models=models)
        self.assertEqual([row["id"] for row in rows], ["audiocpp/asr-one", "zeta/llm-one", "audiocpp/tts-one"])

    def test_recent_runs_filter_image_and_video_views(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"

            def run(case: str, folder: str, name: str) -> None:
                artifacts = root / case / "unreviewed" / folder / "artifacts"
                artifacts.mkdir(parents=True)
                (artifacts / "report.json").write_text(
                    json.dumps({"name": name, "status": "completed"}), encoding="utf-8"
                )

            run("media_inputs/comfyui", "1795578000000000001", "ComfyUI LTX 2.5 video benchmark")
            run("media_inputs/sdcpp", "1795578000000000002", "sd.cpp image screen")
            run("shared/reports", "1795578000000000003", "model-free suite")
            rows = api.recent_runs(roots=(root,), base_dir=base)
            video = api.recent_runs(view="video", roots=(root,), base_dir=base)
            images = api.recent_runs(view="images", roots=(root,), base_dir=base)
        self.assertEqual({row["name"] for row in video}, {"ComfyUI LTX 2.5 video benchmark"})
        self.assertEqual({row["name"] for row in images}, {"sd.cpp image screen"})
        self.assertTrue(all("views" not in row and "case" not in row for row in rows))

    def test_comfyui_is_a_configured_service_with_its_launch_path(self):
        endpoint = api.SERVICE_ENDPOINTS["comfyui"]
        self.assertEqual(endpoint.port, base_cfg.COMFYUI_PORT)
        self.assertEqual(api.SERVICE_BATS["comfyui"], "bat/windows/browser/comfyui/launch_comfyui.bat")

    def test_service_rows_use_their_ids_without_a_separate_label(self):
        from scripts.config.models.catalog import CATEGORIES

        rows = api._service_rows(listening=lambda *_args: {}, ready_probe=lambda _item: False)
        self.assertEqual([row["id"] for row in rows], list(api.SERVICE_ENDPOINTS))
        self.assertTrue(all("label" not in row and "role" not in row for row in rows))
        categories = {row["id"]: row["category"] for row in rows}
        self.assertEqual(categories["audiocpp"], ["asr", "tts"])
        self.assertEqual(categories["sdcpp"], ["image", "video"])
        self.assertEqual(categories["comfyui"], ["image", "video"])
        self.assertTrue(all(set(row["category"]) <= set(CATEGORIES) for row in rows))

    def test_service_categories_reject_names_outside_the_model_catalog_vocabulary(self):
        from scripts.config.models.catalog import CATEGORIES

        self.assertTrue({"asr", "tts", "image", "video"} <= set(CATEGORIES))
        with self.assertRaisesRegex(ValueError, "Unknown model catalog categories"):
            api.ServiceEndpoint(("speech",), 1234)

    def test_ui_metadata_owns_stage_models_combinations_and_commands(self):
        ui = cast(dict[str, Any], api.ui_metadata())
        rows = {row["id"]: row for row in ui["stages"]}
        self.assertEqual(rows["video"]["model"], profile_cfg.default_video_model())
        self.assertEqual(rows["video"]["framework"], "comfyui")
        self.assertEqual(rows["image"]["model"], base_cfg.SDCPP_SERVICE.model)
        self.assertEqual(rows["image"]["framework"], "sdcpp")
        self.assertEqual(rows["image"]["service_id"], "sdcpp")
        self.assertEqual(ui["coding"]["framework"], "strata")
        self.assertEqual(ui["combinations"], list(speech_stages.COMBINATIONS))
        self.assertEqual(rows["video"]["view"], "video")
        self.assertIn("bat/windows/browser/comfyui/launch_comfyui.bat", ui["commands"]["video"])
        self.assertEqual(ui["gateway_links"]["sdcpp"]["href"], "/gateway/sdcpp/v1/models")
        self.assertEqual(ui["gateway_links"]["audiocpp"]["href"], "/gateway/audiocpp/v1/models")
        self.assertEqual(ui["gateway_links"]["comfyui"]["href"], "/gateway/comfyui/")
        self.assertEqual(ui["gateway_links"]["comfyui"]["label"], "comfyui")
        self.assertNotIn("strata", ui["gateway_links"])
        self.assertNotIn("services", ui["commands"])
        self.assertEqual(ui["routes"]["practice"], "/practice?embed=workbench")
        self.assertEqual(ui["routes"]["tts_comparison"], "/test/?embed=comparison")

    def test_recent_runs_reads_the_report_status(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"
            run = root / "case" / "unreviewed" / "1795578000000000000"
            artifacts = run / "artifacts"
            artifacts.mkdir(parents=True)
            (artifacts / "report.json").write_text(
                json.dumps({"name": "case", "status": "completed", "outcome": "unreviewed"}), encoding="utf-8"
            )
            rows = api.recent_runs(roots=(root,), base_dir=base)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "completed")
        self.assertEqual(rows[0]["area"], "case/unreviewed")

    def test_recent_runs_derives_status_from_per_result_states(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"

            def run(name: str, payload: dict[str, object] | None) -> None:
                artifacts = root / "case" / "unreviewed" / name / "artifacts"
                artifacts.mkdir(parents=True)
                if payload is not None:
                    (artifacts / "report.json").write_text(json.dumps(payload), encoding="utf-8")

            run("1795578000000000001", {"name": "done", "results": [{"status": "completed"}]})
            run("1795578000000000002", {"name": "empty", "results": []})
            run("1795578000000000003", None)
            rows = api.recent_runs(roots=(root,), base_dir=base)
        by_id = {row["run_id"]: row["status"] for row in rows}
        self.assertEqual(by_id["1795578000000000001"], "completed")
        self.assertEqual(by_id["1795578000000000002"], "recorded")
        self.assertEqual(by_id["1795578000000000003"], "unrecorded")

    def test_recent_runs_returns_only_the_newest_within_the_limit(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "benchmarks"
            for index, name in enumerate(("1795578000000000001", "1795578000000000002", "1795578000000000003")):
                artifacts = root / "case" / "unreviewed" / name / "artifacts"
                artifacts.mkdir(parents=True)
                (artifacts / "report.json").write_text(
                    json.dumps({"name": f"case-{index}", "status": "completed"}), encoding="utf-8"
                )
                stamp = 1_700_000_000 + index * 100
                os.utime(root / "case" / "unreviewed" / name, (stamp, stamp))
            rows = api.recent_runs(2, roots=(root,), base_dir=base)
        self.assertEqual([row["run_id"] for row in rows], ["1795578000000000003", "1795578000000000002"])

    def test_log_tail_is_bounded_to_allowlisted_roots(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "logs"
            root.mkdir()
            path = root / "one.log"
            path.write_text("first\nsecond\nthird\n", encoding="utf-8")
            text = api.log_tail("logs/one.log", 2, roots=(root,), base_dir=base)
            rows = api._log_rows(roots=(root,), base_dir=base)
            with self.assertRaises(ValueError):
                api.log_tail("../outside.log", roots=(root,), base_dir=base)
        self.assertEqual(text, "second\nthird")
        self.assertEqual(set(rows[0]), {"path", "modified"})

    def test_status_uses_the_existing_sections(self):
        row = cast(api.ModelRow, cast(object, {"id": "a", "installed": True}))
        seams = api.StatusSeams(services=lambda: [], models=lambda: [row], gpu=lambda: None)
        payload = api.status(seams=seams)
        self.assertEqual(payload["models"], {"total": 1, "installed": 1})
        self.assertEqual(payload["services"], [])
        self.assertIn("workbench", payload)


class WorkbenchActionTests(unittest.TestCase):
    def setUp(self):
        actions._owned.clear()

    def tearDown(self):
        actions._owned.clear()

    def test_koboldcpp_is_a_workbench_managed_service(self):
        from scripts.launchers import launch_all

        launches = launch_all.service_launches(include_disabled=True, include_kobold=True)
        self.assertIn("koboldcpp", launches)
        self.assertNotIn("koboldcpp", launch_all.service_launches(include_disabled=True))
        rows = actions.snapshot(seams=actions.ActionSeams(launches=lambda **_kwargs: launches))
        row = next(item for item in rows if item["id"] == "koboldcpp")
        self.assertEqual(row["actions"], ["start", "stop"])
        self.assertFalse(row["owned"])

    def test_start_owns_the_process_it_launches(self):
        process = SimpleNamespace(pid=4321, poll=lambda: None)
        launched = []

        def launch():
            launched.append(True)
            return process

        seams = actions.ActionSeams(
            launches=lambda **_kwargs: {"sdcpp": ("sd.cpp", launch)},
            port_listening=lambda _port: False,
            wait_ready=lambda *_args, **_kwargs: None,
            http_ready=lambda *_args, **_kwargs: True,
        )
        state = actions._start("sdcpp", seams=seams)
        self.assertTrue(state["owned"])
        self.assertEqual(state["pid"], 4321)
        self.assertEqual(len(launched), 1)

    def test_start_leaves_a_service_it_did_not_start(self):
        def launch():
            raise AssertionError("a listening service must not be launched again")

        seams = actions.ActionSeams(
            launches=lambda **_kwargs: {"sdcpp": ("sd.cpp", launch)}, port_listening=lambda _port: True
        )
        with self.assertRaises(RuntimeError):
            actions._start("sdcpp", seams=seams)

    def test_practice_autostart_hosts_the_workspace_in_this_process(self):
        closed: list[str] = []

        class FakeHandler:
            pass

        runtime = SimpleNamespace(
            chat_url=lambda: "http://chat.invalid",
            speech_url=lambda: "http://speech.invalid",
            persist=lambda: None,
            close=lambda: closed.append("runtime"),
        )
        sessions = SimpleNamespace(close=lambda: closed.append("sessions"))
        seams = actions.ActionSeams(
            saved_controls=lambda: SimpleNamespace(engine="engine"),
            practice_runtime=lambda *_args: runtime,
            make_handler=lambda *_args: (FakeHandler, sessions),
        )
        try:
            actions.autostart_practice(seams=seams)
            self.assertTrue(actions._practice_hosted())
            hosted = actions.practice_handler()
            assert hosted is not None
            self.assertIs(hosted[0], FakeHandler)
            actions._teardown_practice()
            self.assertFalse(actions._practice_hosted())
            self.assertEqual(closed, ["sessions", "runtime"])
        finally:
            actions._teardown_practice()

    def test_stop_refuses_a_process_it_does_not_own(self):
        seams = actions.ActionSeams(launches=lambda **_kwargs: {"sdcpp": ("sd.cpp", lambda: None)})
        with self.assertRaises(RuntimeError):
            actions._stop("sdcpp", seams=seams)

    def test_stop_stops_only_the_owned_process(self):
        process = SimpleNamespace(pid=4321, poll=lambda: None)
        actions._owned["sdcpp"] = cast(Any, process)
        stopped: list[tuple[object, str]] = []

        def stop_owned(item: object, *, title: str) -> None:
            stopped.append((item, title))

        seams = actions.ActionSeams(
            launches=lambda **_kwargs: {"sdcpp": ("sd.cpp", lambda: None)}, stop_owned=stop_owned, model_actions={}
        )
        state = actions._stop("sdcpp", seams=seams)
        self.assertEqual(stopped, [(process, "sd.cpp")])
        self.assertFalse(state["owned"])
        self.assertNotIn("sdcpp", actions._owned)

    def test_load_uses_the_owning_service_route(self):
        calls: list[tuple[str, str, dict[str, Any]]] = []

        def post(url: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
            calls.append((url, path, payload))
            return {}

        seams = actions.ActionSeams(
            launches=lambda **_kwargs: {"audiocpp": ("AudioCpp", lambda: None)},
            audio_model=lambda: {"id": "tts"},
            post=post,
        )
        actions._load("audiocpp", seams=seams)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "/v1/models/load")
        self.assertEqual(calls[0][2], {"id": "tts"})

    def test_start_many_starts_each_and_reports_failures(self):
        calls: list[str] = []

        def fake_start(service_id: str) -> dict[str, Any]:
            calls.append(service_id)
            if service_id == "b":
                raise RuntimeError("busy")
            return {"id": service_id, "owned": True}

        payload = actions.start_many(["a", "b", "a"], seams=actions.ActionSeams(start=fake_start))
        self.assertEqual(calls, ["a", "b"])
        self.assertEqual(payload["results"][0]["id"], "a")
        self.assertTrue(payload["results"][0]["state"]["owned"])
        self.assertEqual(payload["results"][1]["id"], "b")
        self.assertIn("busy", payload["results"][1]["error"])

    def test_start_many_refuses_an_empty_selection(self):
        with self.assertRaisesRegex(ValueError, "No services selected"):
            actions.start_many([])

    def test_perform_refuses_an_unknown_action(self):
        with self.assertRaises(ValueError):
            actions.perform("sdcpp", "restart")

    def test_perform_refuses_a_second_action(self):
        self.assertTrue(actions._action_lock.acquire(blocking=False))
        try:
            with self.assertRaises(BlockingIOError):
                actions.perform("sdcpp", "start")
        finally:
            actions._action_lock.release()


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
