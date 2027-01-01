"""Reusable process and JSON fakes for framework updater tests."""

from pathlib import Path
from typing import Any


class FakeResult:
    def __init__(self, stdout: Any = "", returncode: int = 0, stderr: Any = ""):
        self.args: list[str] = []
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


class FakeRun:
    def __init__(self, results):
        self.results = list(results) if isinstance(results, list) else [results]
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        return self.results.pop(0) if self.results else FakeResult()


class FakeJson:
    def __init__(self, payload):
        self.payload = payload
        self.calls: list[object] = []

    def __call__(self, url, *args, **kwargs):
        self.calls.append(url)
        return self.payload


class FakeHttpResponse:
    def __init__(self, content: bytes):
        self.content = content
        self.chunks = [content]

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int = 0):
        return iter(self.chunks)


class MirrorRun(FakeRun):
    """FakeRun that materializes the cooldown mirror clone the pip-constraints step reads."""

    def __call__(self, command, **kwargs):
        result = super().__call__(command, **kwargs)
        if "clone" in command and "cooldown_mirror" in str(command[-1]):
            mirror = Path(command[-1])
            mirror.mkdir(parents=True, exist_ok=True)
            (mirror / "requirements.txt").write_text("requests\ntorch\n", encoding="utf-8")
        if "compile" in command and "-o" in command and not result.returncode:
            Path(command[command.index("-o") + 1]).write_text("requests==2.0\n", encoding="utf-8")
        return result
