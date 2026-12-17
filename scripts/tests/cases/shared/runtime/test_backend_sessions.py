"""Shared benchmark startup reuses user services and cleans up only owned workers."""

import unittest
from pathlib import Path
from typing import Any

import requests

from scripts.benchmarks.shared import backends
from scripts.benchmarks.shared.paths import RunPaths
from scripts.launchers import launch_util
from scripts.tests.cases.suites import live_frameworks


def answer(status: int) -> requests.Response:
    """A real response object, so `ok` and `raise_for_status` behave as they do against a server."""
    response = requests.Response()
    response.status_code = status
    response.url = "http://127.0.0.1/health"
    return response


class _Process:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.returncode: int | None = None
        self.waits: list[float | None] = []

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        self.waits.append(timeout)
        self.returncode = 0
        return 0


class _Monitor:
    def __init__(self, _run: object, _context: object) -> None:
        self.watched: list[tuple[str, list[int]]] = []
        self.stage = ""

    def __enter__(self) -> "_Monitor":
        return self

    def __exit__(self, *_exception: object) -> bool:
        return False

    def watch_backend(self, backend: str, pids: list[int]) -> None:
        self.watched.append((backend, pids))


class BackendSessions(unittest.TestCase):
    def test_live_workflow_refuses_existing_listener_before_spawning(self):
        launches: list[tuple[object, ...]] = []
        kills: list[int] = []

        def spawn(*args: object, **_kwargs: object) -> _Process:
            launches.append(args)
            return _Process(1)

        def listening(_targets: set[str]) -> list[tuple[str, Any]]:
            return [("8888", "42")]

        seams = live_frameworks.FrameworkSeams(listening=listening, spawn=spawn, kill=lambda pid: kills.append(pid))
        with (
            self.assertRaisesRegex(RuntimeError, "sessions retained"),
            live_frameworks.running_framework("audiocpp", seams=seams),
        ):
            pass
        self.assertEqual(launches, [])
        self.assertEqual(kills, [])

    def test_shared_image_readiness_uses_models_route(self):
        from scripts.config import launcher_base as base_cfg
        from scripts.shared import processes

        expected = f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.port}/v1/models"
        self.assertEqual(processes.ready_url("sdcpp", base_cfg.SDCPP_SERVICE.port), expected)
        calls: list[str] = []

        def getter(url: str, **_kwargs: object) -> requests.Response:
            calls.append(url)
            return answer(200)

        self.assertTrue(launch_util.backend_running(base_cfg.SDCPP_SERVICE.port, get=getter))
        self.assertEqual(calls[0], expected)
        self.assertTrue(launch_util.backend_running(18889, backend="sdcpp", get=getter))
        self.assertEqual(calls[1], processes.ready_url("sdcpp", 18889))

    def test_healthy_services_are_reused(self):
        monitor = _Monitor(None, None)
        starts: list[tuple[object, ...]] = []
        kills: list[int] = []
        seams = backends.SessionSeams(
            native_context=lambda _label: {},
            vram=lambda _run, _context: monitor,
            listening_ids=lambda _port: [42],
            probing=lambda *_args, **_kwargs: True,
            starter=lambda *args: starts.append(args),
            kill=lambda pid: kills.append(pid),
        )
        with backends._backend_sessions(RunPaths(Path("run")), ("audio", "kobold"), seams=seams):
            pass
        self.assertEqual(monitor.watched, [("audio", [42]), ("kobold", [42])])
        self.assertEqual(starts, [])
        self.assertEqual(kills, [])

    def test_native_context_refusal_precedes_startup_and_monitoring(self):
        monitors: list[tuple[object, ...]] = []
        starts: list[tuple[object, ...]] = []

        def refuse(_label: str) -> dict[str, Any]:
            raise RuntimeError("sandbox")

        seams = backends.SessionSeams(
            native_context=refuse, vram=lambda *args: monitors.append(args), starter=lambda *args: starts.append(args)
        )
        with (
            self.assertRaisesRegex(RuntimeError, "sandbox"),
            backends._backend_sessions(RunPaths(Path("run")), ("audio",), seams=seams),
        ):
            pass
        self.assertEqual(monitors, [])
        self.assertEqual(starts, [])

    def test_only_owned_process_is_stopped_after_failure(self):
        process = _Process(123)
        starts: list[str] = []
        frees: list[str] = []
        kills: list[int] = []
        probes = iter([True, False])

        def starter(name: str, _run: object, owned: list[object]) -> None:
            starts.append(name)
            owned.append(process)

        seams = backends.SessionSeams(
            native_context=lambda _label: {},
            vram=lambda _run, _context: _Monitor(None, None),
            listening_ids=lambda _port: [42],
            probing=lambda *_args, **_kwargs: next(probes),
            starter=starter,
            kill=lambda pid: kills.append(pid),
            free=lambda backend: frees.append(backend),
        )
        with (
            self.assertRaisesRegex(RuntimeError, "test failure"),
            backends._backend_sessions(RunPaths(Path("run")), ("kobold", "audio"), seams=seams),
        ):
            raise RuntimeError("test failure")
        self.assertEqual(frees, ["audio"])
        self.assertEqual(kills, [123])
        self.assertEqual(process.waits, [10])

    def test_occupied_unhealthy_service_is_never_replaced(self):
        starts: list[tuple[object, ...]] = []
        seams = backends.SessionSeams(
            native_context=lambda _label: {},
            vram=lambda _run, _context: _Monitor(None, None),
            probing=lambda *_args, **_kwargs: False,
            is_listening=lambda _port: True,
            starter=lambda *args: starts.append(args),
        )
        with (
            self.assertRaisesRegex(RuntimeError, "existing services will not be replaced"),
            backends._backend_sessions(RunPaths(Path("run")), ("audio",), seams=seams),
        ):
            pass
        self.assertEqual(starts, [])

    def test_startup_failure_still_cleans_up_owned_process(self):
        process = _Process(456)
        kills: list[int] = []

        def starter(_name: str, _run: object, owned: list[object]) -> None:
            owned.append(process)
            raise RuntimeError("startup failed")

        seams = backends.SessionSeams(
            native_context=lambda _label: {},
            vram=lambda _run, _context: _Monitor(None, None),
            probing=lambda *_args, **_kwargs: False,
            starter=starter,
            kill=lambda pid: kills.append(pid),
            free=lambda _backend: None,
        )
        with (
            self.assertRaisesRegex(RuntimeError, "startup failed"),
            backends._backend_sessions(RunPaths(Path("run")), ("audio",), seams=seams),
        ):
            pass
        self.assertEqual(kills, [456])

    def test_auto_start_can_be_disabled(self):
        starts: list[tuple[object, ...]] = []
        seams = backends.SessionSeams(
            native_context=lambda _label: {},
            vram=lambda _run, _context: _Monitor(None, None),
            probing=lambda *_args, **_kwargs: False,
            starter=lambda *args: starts.append(args),
        )
        with (
            self.assertRaisesRegex(RuntimeError, "automatic startup is disabled"),
            backends._backend_sessions(RunPaths(Path("run")), ("audio",), start_missing=False, seams=seams),
        ):
            pass
        self.assertEqual(starts, [])


if __name__ == "__main__":
    unittest.main()
