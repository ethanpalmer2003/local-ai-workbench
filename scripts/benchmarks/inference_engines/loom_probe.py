"""Ask loom-serve for one device and one model, and report the registration it gives.

A failed registration is terminal: the server states the compiler error and the preparation time at once,
so the probe returns then instead of waiting for a ready model that cannot appear.
"""

import argparse
import json
import socket
import subprocess
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from scripts.config import project_config as project_cfg

MODEL = project_cfg.DATA_DIR / "huggingface" / "models" / "loom" / "qwen2.5-0.5b" / "model.json"
START_SECONDS = 30
WAIT_SECONDS = 60
POLL_SECONDS = 0.5


def serve_exe() -> Path:
    """The wheel's server links the C++ importer. The standalone archive answers `input format 'cxx'`."""
    candidates = (
        project_cfg.FRAMEWORKS_DIR / "loom" / "sdk" / "bin" / project_cfg.exe_name("loom-serve"),
        project_cfg.FRAMEWORKS_DIR / "loom" / "serve" / project_cfg.exe_name("loom-serve"),
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[1]


@dataclass(frozen=True)
class Registration:
    state: str
    error: str = ""
    seconds: float = 0.0


def registration(payload: object) -> list[Registration]:
    """Every model registration a status document names, with its failure and preparation time."""
    rows = []
    items = payload.get("data") if isinstance(payload, dict) else None
    for item in items if isinstance(items, list) else []:
        loom = item.get("loom") if isinstance(item, dict) else None
        if not isinstance(loom, dict):
            continue
        failure = loom.get("error")
        message = failure.get("message") if isinstance(failure, dict) else ""
        duration = loom.get("preparation_duration_ns")
        rows.append(
            Registration(
                state=str(loom.get("registration") or "unknown"),
                error=str(message or ""),
                seconds=float(duration) / 1e9 if isinstance(duration, (int, float)) else 0.0,
            )
        )
    return rows


def settled(rows: list[Registration]) -> bool:
    """True when no registration can change any more: one failed, or all are ready."""
    return any(row.state == "failed" for row in rows) or (bool(rows) and all(row.state == "ready" for row in rows))


def await_registration(
    read: Callable[[], object],
    *,
    seconds: float = WAIT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[Registration]:
    """Poll the status document until it settles or the budget ends. A failure returns at once."""
    deadline = clock() + seconds
    while True:
        rows = registration(read() or {})
        if settled(rows) or clock() >= deadline:
            return rows
        sleep(POLL_SECONDS)


def reader(port: int, timeout: float = 5.0) -> Callable[[], object]:
    """A status read for one server port. An unreachable server is not yet an answer."""

    def read() -> object:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/status", timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError):
            return None

    return read


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def probe(
    device: str, model: Path = MODEL, *, seconds: float = WAIT_SECONDS, serve: Path | None = None
) -> list[Registration]:
    """Start the server on `device`, wait for the model to settle, and stop it again."""
    serve = serve or serve_exe()
    if not serve.is_file():
        raise FileNotFoundError(f"loom-serve is not installed: {serve}")
    if not model.is_file():
        raise FileNotFoundError(f"no Loom model card to probe: {model}")
    port = free_port()
    command = [str(serve), f"--device={device}", f"--model={model}", f"--listen=127.0.0.1:{port}"]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
    try:
        read = reader(port)
        started = time.monotonic()
        while read() is None:
            if process.poll() is not None or time.monotonic() - started > START_SECONDS:
                return []
            time.sleep(POLL_SECONDS)
        return await_registration(read, seconds=seconds)
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="amdgpu", help="loom-serve device URI, e.g. amdgpu, rdna://1, vulkan")
    parser.add_argument("--model", type=Path, default=MODEL, help="model card to register")
    parser.add_argument("--seconds", type=float, default=WAIT_SECONDS, help="longest wait for a registration")
    parser.add_argument("--serve", type=Path, default=None, help="loom-serve executable; defaults to the wheel's")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    try:
        rows = probe(args.device, args.model, seconds=args.seconds, serve=args.serve)
    except (FileNotFoundError, OSError) as error:
        print(f"[FAIL] Loom probe: {error}")
        return 1
    if not rows:
        print(f"[FAIL] {args.device}: the server never answered /v1/status")
        return 1
    for row in rows:
        print(f"{row.state}: {row.seconds:.2f} s{(' - ' + row.error) if row.error else ''}")
    print(f"[{time.perf_counter() - started:.1f} s on {args.device}]")
    return 0 if all(row.state == "ready" for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
