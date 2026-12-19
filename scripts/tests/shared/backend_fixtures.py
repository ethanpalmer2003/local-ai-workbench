"""Reusable adapter setup. Assertions and expected policies stay in each test.

A fixture fake never becomes healthy. Truncating the wait turns an unpatched probe into a fast
TimeoutError instead of a real two-minute startup wait.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.shared.services import native
from scripts.launchers.speech.asr.llamacpp.llama_audio import LlamaAudioBackend
from scripts.shared.wait import wait_ready as real_wait_ready

FIXTURE_READY_TIMEOUT = 0.05


def _bounded_wait_ready(ready, timeout, **kwargs):
    return real_wait_ready(ready, min(timeout, FIXTURE_READY_TIMEOUT), **kwargs)


class _Probe:
    def __init__(self, value: bool) -> None:
        self.value = value
        self.responses: list[bool | BaseException] = []
        self.calls = 0

    def __call__(self, *_args: object) -> bool:
        self.calls += 1
        if self.responses:
            item = self.responses.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        return self.value


class _Process:
    def __init__(self, pid: int = 12345) -> None:
        self.pid = pid
        self.returncode: int | None = None
        self.waits: list[float | None] = []

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        self.waits.append(timeout)
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


@dataclass
class StartupHarness:
    start: Callable[[], Any]
    worker: _Process
    launches: list[dict[str, object]]
    kills: list[int]
    ready: _Probe
    matching: _Probe
    occupied: _Probe
    settings: Any
    seams: native.StartupSeams
    bounded_seams: native.StartupSeams


@contextmanager
def startup_fixture(adapter: Any, settings_key: str, root: Path) -> Iterator[StartupHarness]:
    root = root / settings_key
    root.mkdir(parents=True, exist_ok=True)
    current = getattr(speech_cfg, settings_key)
    files = {key: root / (key + ".fixture") for key in ("exe", "model", "mmproj") if hasattr(current, key)}
    for path in files.values():
        path.touch()
    worker = _Process()
    launches: list[dict[str, object]] = []
    kills: list[int] = []
    ready = _Probe(False)
    matching = _Probe(True)
    occupied = _Probe(False)

    def launch(command: list[str], title: str, **kwargs: object) -> _Process:
        launches.append({"command": command, "title": title, **kwargs})
        return worker

    def stop(process: _Process, title: str = "service", timeout: float = 15) -> None:
        if process.poll() is not None:
            process.wait(timeout=timeout)
            return
        kills.append(process.pid)
        process.wait(timeout=timeout)

    def report(_process: object, _title: str) -> None:
        pass

    seams = native.StartupSeams(
        llama_running=lambda: False,
        port_open=occupied,
        launch=launch,
        wait=real_wait_ready,
        stop=stop,
        report=report,
        logs_dir=root,
    )
    if hasattr(adapter, "BACKEND"):
        backend = adapter.BACKEND
        original = backend.settings
        settings: Any = SimpleNamespace(
            exe=files["exe"],
            model=files["model"],
            mmproj=files["mmproj"],
            port=original.port,
            context_size=original.context_size,
            threads=original.threads,
            max_tokens=original.max_tokens,
        )
        configured = LlamaAudioBackend(cast(Any, settings), alias=backend.alias, label=backend.label, device="Vulkan0")

        def start() -> object:
            return configured.start(ready, matching, seams=seams)

    else:
        settings = replace(current, exe=files["exe"], model=files["model"], device=0)

        def start() -> object:
            return adapter.start(settings=settings, ready_probe=ready, matching_probe=matching, seams=seams)

    yield StartupHarness(
        start,
        worker,
        launches,
        kills,
        ready,
        matching,
        occupied,
        settings,
        seams,
        replace(seams, wait=_bounded_wait_ready),
    )
