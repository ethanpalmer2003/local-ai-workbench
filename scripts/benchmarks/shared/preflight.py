"""Fast prerequisite checks every benchmark runs before it loads a model."""

from collections.abc import Mapping
from pathlib import Path

import psutil

from scripts.launchers import launch_util


def require_paths(entries: Mapping[str, Path | str]) -> None:
    """Named inputs must exist. A missing file fails now, not after a model load."""
    missing = [f"{name}: {path}" for name, path in entries.items() if not Path(path).is_file()]
    if missing:
        raise FileNotFoundError("Missing benchmark inputs: " + "; ".join(missing))


def require_free_ports(ports: Mapping[str, int]) -> None:
    """Ports a run will own must be idle. The caller never waits on someone else's session."""
    busy = [f"{name}: {port}" for name, port in ports.items() if launch_util.port_listening(port)]
    if busy:
        raise RuntimeError("Ports already in use: " + "; ".join(busy))


def require_free_ram(gib: float) -> None:
    """Available RAM must clear the floor now, not trip the mid-run guard after minutes of work."""
    available = psutil.virtual_memory().available / 2**30
    if available < gib:
        raise RuntimeError(f"Only {available:.1f} GiB RAM available; this benchmark needs {gib:.0f} GiB free to start")


def announce(label: str) -> None:
    print(f"[PREFLIGHT] {label}: inputs and ports ready", flush=True)
