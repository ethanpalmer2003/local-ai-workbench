"""The five functions every llama.cpp ASR module exposes, bound to that module's backend.

Two backends share this surface: a caller reaches `command()`, `start()` and the rest by module name,
so both modules had a copy of the same five wrappers. The factory is the one owner of those wrappers
each module binds it to its own `BACKEND`, which keeps the module API and the copy out of the tree.
"""

import subprocess
from collections.abc import Callable, MutableMapping
from typing import Any, NamedTuple, Protocol

Url = Callable[[], str]
Probe = Callable[[], bool]
Command = Callable[[], list[str]]
Launch = Callable[[], subprocess.Popen[Any] | None]


class BackendSurface(NamedTuple):
    """The five functions a llama.cpp ASR module exposes, in the order callers unpack them."""

    url: Url
    ready: Probe
    command: Command
    matching_server: Probe
    start: Launch


class AsrProbe(Protocol):
    """The read-only surface shared by llama.cpp ASR and external transcription backends."""

    def url(self) -> str: ...

    def ready(self) -> bool: ...

    def command(self) -> list[str]: ...


class AsrBackend(AsrProbe, Protocol):
    """The surface a llama.cpp ASR backend module exposes to the runner."""

    def matching_server(self) -> bool: ...

    def start(self, ready: Callable[[], bool], matching: Callable[[], bool]) -> subprocess.Popen[Any] | None: ...


def bind(backend: AsrBackend, namespace: MutableMapping[str, object]) -> BackendSurface:
    """Bind (url, ready, command, matching_server, start) to one backend instance.

    `start` reads the probes out of `namespace` rather than closing over them, because the module
    attribute is the seam a caller patches to steer startup without touching the backend.
    """

    def url() -> str:
        return backend.url()

    def ready() -> bool:
        return backend.ready()

    def command() -> list[str]:
        return backend.command()

    def matching_server() -> bool:
        return backend.matching_server()

    def probe(name: str) -> Callable[[], bool]:
        candidate = namespace[name]
        if not callable(candidate):
            raise TypeError(f"ASR backend module attribute {name} is not callable")
        return lambda: bool(candidate())

    def start() -> subprocess.Popen[Any] | None:
        return backend.start(probe("ready"), probe("matching_server"))

    return BackendSurface(url, ready, command, matching_server, start)
