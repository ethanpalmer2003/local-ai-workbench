"""Residency ordering, native passthrough and owned lifecycle. No GPU inference."""

import subprocess
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

import requests

from scripts.launchers import proxy_util
from scripts.launchers.runtime import image_on_demand as demand
from scripts.launchers.sdcpp import proxy as sdcpp_proxy
from scripts.launchers.sdcpp import server as sdcpp
from scripts.launchers.speech.both.audiocpp import tts_proxy
from scripts.shared.http_server import _server, request
from scripts.tests.shared.process_fixtures import exited_process, running_process


def busy_response(status: int) -> requests.Response:
    """A real response object, so the status and its body behave as they do against a server."""
    response = requests.Response()
    response.status_code = status
    response._content = b'{"status": "busy"}'
    return response


class _FakeNative(demand.NativeModelSessions):
    def __init__(self, *, close_error: Exception | None = None):
        super().__init__()
        self.audio_url = "http://127.0.0.1:1"
        self.image_url = "http://127.0.0.1:2"
        self.changes: list[str] = []
        self.ensures: list[bool] = []
        self.started: list[bool] = []
        self.closes: list[bool] = []
        self.log: list[tuple[str, str]] = []
        self.close_error = close_error

    def start(self) -> None:
        self.started.append(True)

    def change(self, target: str) -> None:
        self.changes.append(target)
        self.log.append(("change", target))

    def ensure_image_loaded(self) -> None:
        self.ensures.append(True)
        self.log.append(("ensure", ""))

    def close(self) -> None:
        self.closes.append(True)
        if self.close_error is not None:
            raise self.close_error


class _Server:
    def __init__(self, index: int):
        self.index = index
        self.shutdowns: list[bool] = []

    def shutdown(self) -> None:
        self.shutdowns.append(True)


def _raise(error: Exception) -> dict[str, object]:
    raise error


def _unstarted_kobold() -> subprocess.Popen[Any]:
    raise AssertionError("start_kobold must not run")


class ResidencyTests(unittest.TestCase):
    def test_failed_image_request_releases_lease_and_restores_conversation(self):
        native = _FakeNative()
        pipeline = demand.ImageSessionPipeline(_unstarted_kobold, seams=demand.PipelineSeams(native=native))
        with (
            self.assertRaisesRegex(RuntimeError, "generation failed"),
            pipeline.scope("image")("POST", "/v1/images/generations"),
        ):
            raise RuntimeError("generation failed")
        self.assertEqual(native.changes, ["image", "conversation"])
        self.assertEqual(native.ensures, [True])
        self.assertEqual(pipeline.coordinator.mode, "conversation")
        self.assertEqual(pipeline.coordinator.active, 0)

    def test_same_mode_requests_overlap_and_do_not_reload(self):
        changes: list[str] = []
        coordinator = demand.ResidencyCoordinator(changes.append, 1)
        with coordinator.lease("conversation"), coordinator.lease("conversation"):
            self.assertEqual(coordinator.active, 2)
        self.assertEqual(changes, ["conversation"])
        self.assertEqual(coordinator.active, 0)

    def test_mode_change_waits_for_active_request_then_has_fifo_priority(self):
        changed, completed = [], []
        coordinator = demand.ResidencyCoordinator(changed.append, 2)
        ready, release = threading.Event(), threading.Event()

        def image():
            with coordinator.lease("image"):
                completed.append("image")
                ready.set()
                release.wait(2)

        def conversation():
            with coordinator.lease("conversation"):
                completed.append("conversation")

        with coordinator.lease("conversation"):
            first = threading.Thread(target=image)
            first.start()
            with coordinator.condition:
                self.assertTrue(coordinator.condition.wait_for(lambda: len(coordinator.queue) == 1, 1))
            second = threading.Thread(target=conversation)
            second.start()
            self.assertFalse(ready.is_set())
        self.assertTrue(ready.wait(1))
        self.assertEqual(completed, ["image"])
        release.set()
        first.join(2)
        second.join(2)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(completed, ["image", "conversation"])
        self.assertEqual(changed, ["conversation", "image", "conversation"])

    def test_failed_transition_does_not_poison_queue(self):
        outcomes: list[Exception | None] = [RuntimeError("load failed"), None]

        def change(_target: str) -> None:
            outcome = outcomes.pop(0)
            if outcome is not None:
                raise outcome

        coordinator = demand.ResidencyCoordinator(change, 1)
        with self.assertRaisesRegex(RuntimeError, "load failed"), coordinator.lease("image"):
            pass
        with coordinator.lease("conversation"):
            self.assertEqual(coordinator.active, 1)
        self.assertFalse(coordinator.queue)
        self.assertFalse(coordinator.switching)

    def test_timeout_and_shutdown_release_waiting_tickets(self):
        changes: list[str] = []
        coordinator = demand.ResidencyCoordinator(changes.append, 0)
        with coordinator.lease("conversation"), self.assertRaises(TimeoutError), coordinator.lease("image"):
            pass
        self.assertFalse(coordinator.queue)
        coordinator.close()
        with self.assertRaisesRegex(RuntimeError, "stopping"), coordinator.lease("image"):
            pass
        self.assertFalse(coordinator.queue)

    def test_metadata_and_management_do_not_switch_modes(self):
        native = _FakeNative()
        pipeline = demand.ImageSessionPipeline(_unstarted_kobold, seams=demand.PipelineSeams(native=native))
        for backend, method, path in (
            ("audio", "POST", "/v1/models/unload"),
            ("image", "POST", "/sdcpp/v1/models/load"),
            ("image", "GET", "/sdcpp/v1/models/status"),
            ("kobold", "GET", "/health"),
        ):
            with pipeline.scope(backend)(method, path):
                pass
        self.assertEqual(native.changes, [])
        self.assertEqual(native.ensures, [])
        self.assertIsNone(pipeline.coordinator.mode)

    def test_image_generation_checks_native_context_inside_lease(self):
        native = _FakeNative()
        pipeline = demand.ImageSessionPipeline(_unstarted_kobold, seams=demand.PipelineSeams(native=native))
        with pipeline.scope("image")("POST", "/v1/images/generations?test=1"):
            pass
        self.assertEqual(native.log, [("change", "image"), ("ensure", "")])
        self.assertEqual(pipeline.coordinator.mode, "image")


class NativePassthroughTests(unittest.TestCase):
    def test_native_busy_response_does_not_restart_or_cancel_active_jobs(self):
        restarts: list[Exception] = []
        busy = requests.HTTPError("http://localhost", response=busy_response(409))
        sessions = demand.NativeModelSessions(
            seams=demand.NativeSeams(call=lambda *_args: _raise(busy), restart=restarts.append)
        )
        with self.assertRaises(requests.HTTPError):
            sessions._unload_image()
        self.assertEqual(restarts, [])

    def test_native_unload_fault_uses_explicit_owned_server_recovery(self):
        restarts: list[Exception] = []
        sessions = demand.NativeModelSessions(
            seams=demand.NativeSeams(
                call=lambda *_args: _raise(TimeoutError("native control timed out")), restart=restarts.append
            )
        )
        sessions._unload_image()
        self.assertEqual(len(restarts), 1)
        self.assertIsInstance(restarts[0], TimeoutError)

    def test_fault_restart_replaces_only_the_owned_image_process(self):
        audio, old, new = (running_process(pid=pid) for pid in (100, 123, 456))
        stopped: list[int] = []
        started: list[bool] = []
        waited: list[bool] = []
        sessions = demand.NativeModelSessions(
            seams=demand.NativeSeams(
                stop_process=lambda process, *_args, **_kwargs: stopped.append(process.pid),
                port_listening=lambda _port: False,
                start_image=lambda: started.append(True) or new,
                wait_servers=lambda: waited.append(True),
                monotonic=lambda: 0.0,
            )
        )
        sessions.processes = [audio, old]
        sessions._restart_image_server(TimeoutError("hung control"))
        self.assertEqual(stopped, [123])
        self.assertEqual(started, [True])
        self.assertEqual(waited, [True])
        self.assertEqual(sessions.processes, [audio, new])
        self.assertEqual(sessions.restarts[-1]["new_pid"], 456)

    def test_recovery_does_not_replace_an_occupied_unowned_listener(self):
        clock = iter([0.0, 0.0, 11.0])
        started: list[bool] = []
        waited: list[bool] = []

        def start_image() -> subprocess.Popen[Any]:
            started.append(True)
            raise AssertionError("must not replace the listener")

        sessions = demand.NativeModelSessions(
            seams=demand.NativeSeams(
                port_listening=lambda _port: True,
                monotonic=lambda: next(clock),
                start_image=start_image,
                wait_servers=lambda: waited.append(True),
            )
        )
        old = exited_process(pid=123, exit_code=0)
        audio = running_process(pid=100)
        sessions.processes = [audio, old]
        with self.assertRaisesRegex(RuntimeError, "unowned"):
            sessions._restart_image_server(TimeoutError())
        self.assertEqual(started, [])
        self.assertEqual(waited, [])
        self.assertEqual(sessions.processes, [audio, old])
        self.assertEqual(sessions.restarts, [])

    def test_failed_native_image_load_restores_audio_without_stopping_servers(self):
        stopped: list[int] = []
        paths: list[str] = []
        outcomes: list[dict[str, object] | Exception] = [{}, RuntimeError("load failed"), {}, {}]

        def call(_base: str, path: str, _payload: dict[str, object] | None) -> dict[str, object]:
            paths.append(path)
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        sessions = demand.NativeModelSessions(
            seams=demand.NativeSeams(
                call=call, stop_process=lambda process, *_args, **_kwargs: stopped.append(process.pid)
            )
        )
        sessions.image_selection = {"recipe": "test", "models": {"model": "native-id"}}
        with self.assertRaisesRegex(RuntimeError, "load failed"):
            sessions.change("image")
        self.assertEqual(
            paths, ["/v1/models/unload", "/sdcpp/v1/models/load", "/sdcpp/v1/models/unload", "/v1/models/load"]
        )
        self.assertEqual(stopped, [])

    def test_cleanup_failure_does_not_skip_other_owned_resources(self):
        native = _FakeNative(close_error=RuntimeError("native cleanup failed"))
        stopped: list[int] = []
        pipeline = demand.ImageSessionPipeline(
            _unstarted_kobold,
            seams=demand.PipelineSeams(
                native=native, stop_process=lambda process, *_args, **_kwargs: stopped.append(process.pid)
            ),
        )
        process = running_process(pid=123)
        frontend = _Server(1)
        pipeline.kobold_process = process
        pipeline.servers.append(cast(ThreadingHTTPServer, cast(object, frontend)))
        with self.assertRaises(ExceptionGroup):
            pipeline.close()
        self.assertEqual(native.closes, [True])
        self.assertEqual(stopped, [123])
        self.assertEqual(frontend.shutdowns, [True])

    def test_management_bytes_and_native_error_passthrough_for_both_proxies(self):
        observed = []
        transforms: list[dict[str, object]] = []

        def transform(payload: dict[str, object]) -> dict[str, object]:
            transforms.append(payload)
            raise AssertionError("management must not be transformed")

        class Native(BaseHTTPRequestHandler):
            def do_POST(self):
                observed.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
                proxy_util.send_bytes(self, 409, b"native error: opaque bytes", "text/plain")

            def log_message(self, format, *args):
                pass

        served: list[type[BaseHTTPRequestHandler]] = []

        def capture(handler: type[BaseHTTPRequestHandler], *_args: object) -> None:
            served.append(handler)

        with _server(Native) as upstream:
            for module, path in ((proxy_util, "/sdcpp/v1/models/unload"), (tts_proxy, "/v1/models/unload")):
                if module is proxy_util:
                    module.run_json_proxy(
                        demand.base_cfg.SDCPP_SERVICE,
                        upstream,
                        transform=transform,
                        transform_paths=sdcpp_proxy.TRANSFORM_PATHS,
                        serve=capture,
                    )
                else:
                    module.run_tts_json_proxy(
                        demand.speech_cfg.AUDIOCPP_SERVICE, upstream, transform=transform, serve=capture
                    )
                handler = served[-1]
                body = b'{ "opaque-native-command": ??? }\n'
                with _server(handler) as url:
                    status, response, _ = request(url + path, body)
                self.assertEqual((status, response), (409, b"native error: opaque bytes"))
                self.assertEqual(observed[-1], (path, body))
                self.assertEqual(transforms, [])

    def test_empty_sdcpp_start_does_not_change_standalone(self):
        commands: list[list[str]] = []

        def launch(cmd: list[str], **_kwargs: object) -> object:
            commands.append(cmd)
            return object()

        sdcpp.launch(load_model_on_start=False, launch_process_fn=launch)
        self.assertNotIn("-m", commands[0])
        sdcpp.launch(launch_process_fn=launch)
        self.assertIn("-m", commands[1])

    def test_occupied_port_refused_before_starting_any_process(self):
        starts: list[bool] = []

        def start_kobold() -> subprocess.Popen[Any]:
            starts.append(True)
            raise AssertionError("kobold must not start on an occupied port")

        pipeline = demand.ImageSessionPipeline(
            start_kobold, seams=demand.PipelineSeams(llama_running=lambda: False, port_listening=lambda _port: True)
        )
        with self.assertRaisesRegex(RuntimeError, "occupied"):
            pipeline.start()
        self.assertEqual(starts, [])

    def test_proxy_start_failure_closes_the_processes_already_started(self):
        process = running_process(pid=123)
        stopped: list[int] = []
        native = _FakeNative()

        def fail_proxies() -> None:
            raise RuntimeError("proxy failed")

        pipeline = demand.ImageSessionPipeline(
            lambda: cast(subprocess.Popen[Any], process),
            seams=demand.PipelineSeams(
                native=native,
                check_ports=lambda: None,
                start_proxies=fail_proxies,
                stop_process=lambda item, *_args, **_kwargs: stopped.append(item.pid),
            ),
        )
        with self.assertRaisesRegex(RuntimeError, "proxy failed"):
            pipeline.start()
        self.assertEqual(native.closes, [True])
        self.assertEqual(stopped, [123])

    def test_load_model_waits_for_the_warmup_request(self):
        calls: list[dict[str, object]] = []

        def trigger(**kwargs: object) -> None:
            calls.append(kwargs)

        sdcpp_proxy.load_model(port_open=lambda _port: True, trigger=trigger)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["enabled"])
        self.assertFalse(calls[0]["background"])

    def test_preload_failure_closes_proxies_and_processes(self):
        process = running_process(pid=123)
        stopped: list[int] = []
        native = _FakeNative()
        servers = [_Server(index) for index in range(3)]

        def fail_preload() -> None:
            raise RuntimeError("preload failed")

        pipeline = demand.ImageSessionPipeline(
            lambda: cast(subprocess.Popen[Any], process),
            seams=demand.PipelineSeams(
                native=native,
                check_ports=lambda: None,
                start_proxies=lambda: None,
                preload=fail_preload,
                stop_process=lambda item, *_args, **_kwargs: stopped.append(item.pid),
            ),
        )
        pipeline.servers = cast(list[ThreadingHTTPServer], cast(object, servers))
        with self.assertRaisesRegex(RuntimeError, "preload failed"):
            pipeline.start()
        self.assertEqual(native.closes, [True])
        self.assertEqual(stopped, [123])
        self.assertEqual([server.shutdowns for server in servers], [[True], [True], [True]])


if __name__ == "__main__":
    unittest.main()
