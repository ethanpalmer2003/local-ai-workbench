"""Reusable process and JSON fakes for framework updater tests."""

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
