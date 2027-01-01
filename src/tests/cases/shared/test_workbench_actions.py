"""Workbench action ownership, model routes and listener autostart."""

import os
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from src.config import launcher_profiles as profile_cfg
from src.launchers import launch_all
from src.launchers.workbench import actions, endpoints


class WorkbenchActionTests(unittest.TestCase):
    def setUp(self):
        actions._owned.clear()
        actions._hosted.clear()

    def tearDown(self):
        actions._owned.clear()
        actions._hosted.clear()

    @contextmanager
    def _non_hosted_endpoint(self):
        endpoints.LISTENER_ENDPOINTS["strata"] = endpoints.ServiceEndpoint(8099)
        try:
            yield "strata"
        finally:
            endpoints.LISTENER_ENDPOINTS.pop("strata", None)

    def test_workbench_actions_expose_every_listener_service(self):
        rows = actions.snapshot()
        ids = {row["id"] for row in rows}
        self.assertEqual(ids, set(endpoints.LISTENER_ENDPOINTS))
        self.assertIn("koboldcpp", ids)
        self.assertIn("asr", ids)
        self.assertIn("sdcpp", ids)
        self.assertIn("comfyui", ids)
        self.assertIn("openwebui", ids)
        self.assertNotIn("strata", ids)
        states = {row["id"]: row["actions"] for row in rows}
        self.assertIn("listener-start", states["openwebui"])
        self.assertIn("listener-stop", states["openwebui"])

    def test_default_frameworks_cover_catalog_and_coding_uses_default_stack(self):
        from src.config.models.catalog import CATEGORIES
        from src.config.shared import default_stack
        from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS

        self.assertEqual(set(DEFAULT_FRAMEWORKS), set(CATEGORIES))
        backend = default_stack.load().backend.replace(".", "").replace(" ", "").lower()
        self.assertEqual(DEFAULT_FRAMEWORKS["llm-coding"], backend)

    def test_start_owns_the_process_it_launches(self):
        process = SimpleNamespace(pid=4321, poll=lambda: None)
        launched = []

        def launch():
            launched.append(True)
            return process

        with self._non_hosted_endpoint() as service_id:
            seams = actions.ActionSeams(
                launches=lambda **_kwargs: {service_id: ("Strata", launch)},
                port_listening=lambda _port: False,
                wait_ready=lambda *_args, **_kwargs: None,
                http_ready=lambda *_args, **_kwargs: True,
            )
            state = actions._start(service_id, seams=seams)
        self.assertTrue(state["owned"])
        self.assertEqual(state["pid"], 4321)
        self.assertEqual(len(launched), 1)

    def test_start_leaves_a_service_it_did_not_start(self):
        def launch():
            raise AssertionError("a listening service must not be launched again")

        with self._non_hosted_endpoint() as service_id:
            seams = actions.ActionSeams(
                launches=lambda **_kwargs: {service_id: ("Strata", launch)}, port_listening=lambda _port: True
            )
            with self.assertRaises(RuntimeError):
                actions._start(service_id, seams=seams)

    def test_open_webui_launch_disables_hugging_face_downloads(self):
        env = launch_all._open_webui_env(Path("data"))
        self.assertEqual(env["OFFLINE_MODE"], "true")
        self.assertEqual(env["HF_HUB_OFFLINE"], "1")
        self.assertEqual(env["EMBEDDING_MODEL_AUTO_UPDATE"], "false")
        self.assertEqual(env["RAG_EMBEDDING_MODEL_AUTO_UPDATE"], "false")

    def test_lazy_proxy_reports_missing_backend_as_503(self):
        from src.launchers import proxy_lazy

        class FakeBackend:
            port = 1
            idle_timeout_s = 1

            def acquire(self, model=None):
                raise FileNotFoundError("framework binary missing")

            def release(self):
                pass

        class FakeHandler:
            backend = FakeBackend()

            def __init__(self):
                self.responses = []
                self.path = "/"
                self.headers = {}

            def _send_error(self, status, message, code, **kwargs):
                self.responses.append((status, message, code))

        handler = FakeHandler()
        proxy_lazy.LazyHandler._serve_request(cast(Any, handler), "GET", b"")
        self.assertEqual(handler.responses, [(503, "framework binary missing", "backend_unavailable")])

    def test_relay_proxy_reports_missing_upstream_as_503(self):
        import json
        from io import BytesIO

        import requests

        from src.launchers import proxy_util

        class Handler:
            def __init__(self):
                self.status = None
                self.body = b""
                self.wfile = BytesIO()

            def send_response(self, status):
                self.status = status

            def send_header(self, _key, _value):
                pass

            def end_headers(self):
                pass

        handler = Handler()
        proxy_util.forward_upstream_error(cast(Any, handler), "test", requests.ConnectionError("refused"))
        handler.body = handler.wfile.getvalue()
        self.assertEqual(handler.status, 503)
        payload = json.loads(handler.body)
        self.assertEqual(payload["error"]["type"], "backend_unavailable")
        self.assertIn("backend unavailable", payload["error"]["message"])

    def test_local_listeners_autostart_without_starting_frameworks(self):
        started: list[str] = []

        def start(service_id: str) -> dict[str, Any]:
            started.append(service_id)
            return {"id": service_id}

        seams = actions.ActionSeams(port_listening=lambda _port: False, start=start)
        actions.autostart_local_listeners(seams=seams)
        self.assertEqual(started, list(endpoints.LOCAL_LISTENERS))
        self.assertIn("openwebui", started)

    def test_local_listeners_autostart_leave_a_listening_service_alone(self):
        started: list[str] = []
        busy = endpoints.SERVICE_ENDPOINTS["polystrata"].port

        def start(service_id: str) -> dict[str, Any]:
            started.append(service_id)
            return {"id": service_id}

        seams = actions.ActionSeams(port_listening=lambda port: port == busy, start=start)
        actions.autostart_local_listeners(seams=seams)
        expected = [service for service in endpoints.LOCAL_LISTENERS if service != "polystrata"]
        self.assertEqual(started, expected)

    def test_local_listener_framework_start_and_stop_leaves_listener_running(self):
        class FakeThread:
            def is_alive(self) -> bool:
                return True

        class FakeBackend:
            def __init__(self) -> None:
                self.loaded = False

            def start_backend(self) -> None:
                self.loaded = True

            def stop_backend(self) -> None:
                self.loaded = False

        backend = FakeBackend()
        listener = SimpleNamespace(thread=FakeThread(), backend=backend, stop=lambda: None)
        actions._hosted["polystrata"] = cast(Any, listener)
        seams = actions.ActionSeams(port_listening=lambda _port: False)
        started = actions._start("polystrata", seams=seams)
        self.assertTrue(started["framework_loaded"])
        self.assertTrue(started["owned"])
        stopped = actions._stop("polystrata", seams=seams)
        self.assertFalse(stopped["framework_loaded"])
        self.assertFalse(stopped["owned"])
        self.assertIs(actions._hosted["polystrata"], listener)

    def test_local_listener_starts_and_stops_inside_workbench(self):
        stopped: list[str] = []
        started: list[tuple[str, int, int]] = []

        class FakeThread:
            def is_alive(self) -> bool:
                return True

        class FakeListener:
            thread = FakeThread()

            def stop(self) -> None:
                stopped.append("listener")

        listener = FakeListener()

        def start(service_id: str, *, public_port: int, internal_port: int, quiet: bool = False) -> FakeListener:
            started.append((service_id, public_port, internal_port))
            return listener

        launch_calls: list[str] = []
        seams = actions.ActionSeams(
            launches=lambda **_kwargs: {"polystrata": ("PolyStrata", lambda: launch_calls.append("process"))},
            port_listening=lambda _port: False,
        )
        original = actions.local_listeners.start
        actions.local_listeners.start = start
        try:
            state = actions._start("polystrata", seams=seams)
            self.assertTrue(state["owned"])
            self.assertEqual(state["pid"], os.getpid())
            self.assertIs(actions._hosted["polystrata"], listener)
            stopped_state = actions._stop("polystrata", seams=seams)
        finally:
            actions.local_listeners.start = original
        endpoint = endpoints.SERVICE_ENDPOINTS["polystrata"]
        self.assertEqual(started, [("polystrata", endpoint.port, endpoint.internal_port)])
        self.assertEqual(launch_calls, [])
        self.assertEqual(stopped, ["listener"])
        self.assertFalse(stopped_state["owned"])
        self.assertNotIn("polystrata", actions._hosted)

    def test_hosted_asr_listener_does_not_require_stack_launcher(self):
        class FakeThread:
            def is_alive(self) -> bool:
                return True

        class FakeHandler:
            pass

        listener = SimpleNamespace(thread=FakeThread(), stop=lambda: None)
        started: list[str] = []
        runtime = SimpleNamespace(
            controls=SimpleNamespace(engine=profile_cfg.DEFAULT_ASR),
            chat_url=lambda: "http://chat.invalid",
            speech_url=lambda: "http://speech.invalid",
            persist=lambda: None,
            close=lambda: None,
        )
        sessions = SimpleNamespace(close=lambda: None)

        def start(service_id: str, **kwargs: object) -> object:
            started.append(service_id)
            return listener

        seams = actions.ActionSeams(
            launches=lambda **_kwargs: {},
            port_listening=lambda _port: False,
            saved_controls=lambda: SimpleNamespace(engine=profile_cfg.DEFAULT_ASR),
            practice_runtime=lambda *_args: runtime,
            make_handler=lambda *_args: (FakeHandler, sessions),
        )
        original = actions.local_listeners.start
        actions.local_listeners.start = start
        try:
            state = actions._start("asr", seams=seams)
        finally:
            actions.local_listeners.start = original
            actions._teardown_practice()
        self.assertTrue(state["owned"])
        self.assertEqual(state["pid"], os.getpid())
        self.assertEqual(started, ["asr"])
        self.assertIs(actions._hosted["asr"], listener)

    def test_local_listener_stop_closes_every_hosted_listener(self):
        stopped: list[str] = []

        class FakeThread:
            def is_alive(self) -> bool:
                return True

        class FakeListener:
            thread = FakeThread()

            def __init__(self, name: str) -> None:
                self.name = name

            def stop(self) -> None:
                stopped.append(self.name)

        actions._hosted["llamacpp"] = cast(Any, FakeListener("llamacpp"))
        actions._hosted["polystrata"] = cast(Any, FakeListener("polystrata"))
        actions.stop_local_listeners()
        self.assertEqual(sorted(stopped), ["llamacpp", "polystrata"])
        self.assertEqual(actions._hosted, {})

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
        with self._non_hosted_endpoint() as service_id:
            seams = actions.ActionSeams(launches=lambda **_kwargs: {service_id: ("Strata", lambda: None)})
            with self.assertRaises(RuntimeError):
                actions._stop(service_id, seams=seams)

    def test_stop_stops_only_the_owned_process(self):
        process = SimpleNamespace(pid=4321, poll=lambda: None)
        stopped: list[tuple[object, str]] = []

        def stop_owned(item: object, *, title: str) -> None:
            stopped.append((item, title))

        with self._non_hosted_endpoint() as service_id:
            actions._owned[service_id] = cast(Any, process)
            seams = actions.ActionSeams(
                launches=lambda **_kwargs: {service_id: ("Strata", lambda: None)},
                stop_owned=stop_owned,
                model_actions={},
            )
            state = actions._stop(service_id, seams=seams)
        self.assertEqual(stopped, [(process, "Strata")])
        self.assertFalse(state["owned"])
        self.assertNotIn("strata", actions._owned)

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
        actions.perform("audiocpp", "load", seams=seams)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "/v1/models/load")
        self.assertEqual(calls[0][2], {"id": "tts"})

    def test_stage_model_actions_use_the_speech_lifecycle_not_the_framework(self):
        class FakeLifecycle:
            def __init__(self) -> None:
                self.modes = {"videogen": "unloaded"}
                self.states = {"videogen": "unloaded"}
                self.released: list[str] = []

            def release(self, stage: str) -> None:
                self.released.append(stage)
                self.states[stage] = "unloaded"

        class FakeRuntime:
            def __init__(self) -> None:
                self.lifecycle = FakeLifecycle()
                self.loaded: list[str] = []

            def load(self, stage: str) -> None:
                self.loaded.append(stage)
                self.lifecycle.states[stage] = "loaded"

            def snapshot(self) -> dict[str, Any]:
                return {"stages": {}}

        runtime = FakeRuntime()
        original = (actions._practice_runtime, actions._practice_sessions, actions._practice_handler_class)
        actions._practice_runtime = runtime
        actions._practice_sessions = SimpleNamespace(reset=lambda _engine: None)
        actions._practice_handler_class = cast(Any, object)
        seams = actions.ActionSeams(port_listening=lambda _port: False)
        try:
            actions.perform("comfyui", "load", stage="videogen", seams=seams)
            self.assertEqual(runtime.loaded, ["videogen"])
            self.assertEqual(runtime.lifecycle.modes["videogen"], "preload")
            actions.perform("comfyui", "unload", stage="videogen", seams=seams)
        finally:
            actions._practice_runtime, actions._practice_sessions, actions._practice_handler_class = original
        self.assertEqual(runtime.lifecycle.modes["videogen"], "unloaded")
        self.assertEqual(runtime.lifecycle.released, ["videogen"])

    def test_coding_model_actions_call_the_backend_model_methods(self):
        calls: list[tuple[str, str | None]] = []
        backend = SimpleNamespace(
            loaded=False,
            load_model=lambda model: calls.append(("load", model)),
            unload_model=lambda: calls.append(("unload", None)),
        )
        listener = SimpleNamespace(thread=SimpleNamespace(is_alive=lambda: True), backend=backend, stop=lambda: None)
        actions._hosted["llamacpp"] = cast(Any, listener)
        seams = actions.ActionSeams(port_listening=lambda _port: False)
        try:
            actions.perform("llamacpp", "load", model="Muse-Glimmer", seams=seams)
            actions.perform("llamacpp", "unload", seams=seams)
        finally:
            actions._hosted.pop("llamacpp", None)
        self.assertEqual(calls, [("load", "Muse-Glimmer"), ("unload", None)])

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

    def test_sdcpp_listener_ignores_workbench_cli_args(self):
        from src.launchers.sdcpp import proxy as sdcpp_proxy
        from src.launchers.workbench import local_listeners

        seen: list[dict[str, Any]] = []
        original = sdcpp_proxy.start_listener

        def fake_start_listener(**kwargs):
            seen.append(kwargs)
            return SimpleNamespace()

        sdcpp_proxy.start_listener = fake_start_listener
        try:
            local_listeners.start("sdcpp", public_port=1234, internal_port=1235, quiet=True)
        finally:
            sdcpp_proxy.start_listener = original
        self.assertEqual(seen[0]["extra_args"], [])

    def test_select_sdcpp_profile_delegates_to_hosted_backend(self):
        seen: list[str] = []

        class FakeThread:
            def is_alive(self) -> bool:
                return True

        backend = SimpleNamespace(select_profile=seen.append, loaded=False)
        actions._hosted["sdcpp"] = cast(Any, SimpleNamespace(thread=FakeThread(), backend=backend, stop=lambda: None))
        try:
            state = actions.select_sdcpp_profile("z-image-turbo-q4")
        finally:
            actions._hosted.clear()
        self.assertEqual(seen, ["z-image-turbo-q4"])
        self.assertEqual(state["id"], "sdcpp")

    def test_sdcpp_lazy_backend_tracks_the_selected_profile(self):
        from dataclasses import replace

        from src.config import launcher_base as base_cfg
        from src.launchers.sdcpp import proxy as sdcpp_proxy

        service = replace(base_cfg.SDCPP_SERVICE)
        backend = sdcpp_proxy.SdcppLazyBackend(service, ["--usage-profile", "shared"], lambda **_kwargs: None)
        backend.select_profile("z-image-turbo-q4")
        self.assertEqual(backend.model_profile, "z-image-turbo-q4")
        self.assertEqual(backend.models_payload()["data"][0]["id"], "z-image-turbo-q4")
        self.assertEqual(backend.health_extra()["model"], "z-image-turbo-q4")
        self.assertEqual(
            sdcpp_proxy._profile_args(["--usage-profile", "shared", "--model-profile", "old"], "z-image-turbo-q4"),
            ["--usage-profile", "shared", "--model-profile", "z-image-turbo-q4"],
        )
        with self.assertRaises(ValueError):
            backend.select_profile("missing-profile")
