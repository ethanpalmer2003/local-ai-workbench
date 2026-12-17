"""Fast prerequisite checks every benchmark runs before it loads a model."""

import socket
from collections.abc import Callable, Mapping
from pathlib import Path

from scripts.launchers import launch_util


def free_port() -> int:
    """A port the OS just confirmed is free."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def require_paths(entries: Mapping[str, Path | str]) -> None:
    """Named inputs must exist. A missing file fails now, not after a model load."""
    missing = [f"{name}: {path}" for name, path in entries.items() if not Path(path).is_file()]
    if missing:
        raise FileNotFoundError("Missing benchmark inputs: " + "; ".join(missing))


def require_free_ports(ports: Mapping[str, int], *, listening: Callable[[int], bool] | None = None) -> None:
    """Ports a run will own must be idle. The caller never waits on someone else's session."""
    probe = launch_util.port_listening if listening is None else listening
    busy = [f"{name}: {port}" for name, port in ports.items() if probe(port)]
    if busy:
        raise RuntimeError("Ports already in use: " + "; ".join(busy))


def announce(label: str) -> None:
    print(f"[PREFLIGHT] {label}: inputs and ports ready", flush=True)
