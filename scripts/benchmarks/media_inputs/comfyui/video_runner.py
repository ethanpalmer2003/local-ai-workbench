"""Shared ComfyUI server launch, workflow execution and VRAM measurement helpers."""

import argparse
import asyncio
import json
import os
import re
import socket
import subprocess
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, BinaryIO, TextIO

import aiohttp
import requests
from tqdm import tqdm

from scripts.benchmarks.shared.benchmark import workflow_timing
from scripts.benchmarks.shared.paths import RunPaths
from scripts.benchmarks.shared.reporting import write_results
from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers import launch_util
from scripts.launchers.runtime import gpu_memory
from scripts.launchers.runtime.resources import start_process_resources, stop_resource_watcher, summarize_resources
from scripts.shared.platform import api as platform_api
from scripts.shared.wait import wait_ready

WRAPPER = project_cfg.BAT_DIR / "windows/browser/comfyui/launch_comfyui.bat"
SocketFactory = Callable[[], Any]
ProgressFactory = Callable[..., Any]


def launch_options() -> tuple[list[str], dict[str, str]]:
    wrapper = WRAPPER
    settings = dict(re.findall(r'(?m)^[ \t]*set "([A-Z_0-9]+)=([^"\r\n]*)"', wrapper.read_text(encoding="utf-8")))
    flags = ["--disable-partner-nodes", "--disable-pinned-memory", "--enable-manager", "--enable-manager-legacy-ui"]
    for setting, on, off in (
        ("DISABLE_TRITON", "--disable-triton-backend", "--enable-triton-backend"),
        ("DYNAMIC_VRAM", "--enable-dynamic-vram", "--disable-dynamic-vram"),
    ):
        if settings.get(setting) in {"0", "1"}:
            flags.append(on if settings[setting] == "1" else off)
    if "ATTENTION" in settings:
        flags.append(
            {
                "sage": "--use-sage-attention",
                "flash": "--use-flash-attention",
                "pytorch": "--use-pytorch-cross-attention",
            }[settings["ATTENTION"]]
        )
    if "CACHE_MODE" in settings:
        flags.append({"none": "--cache-none", "ram": "--cache-ram"}[settings["CACHE_MODE"]])
    if settings.get("SMART_MEMORY") == "0":
        flags.append("--disable-smart-memory")
    headroom = os.environ.get("COMFYUI_VRAM_HEADROOM") or settings.get("VRAM_HEADROOM")
    if headroom:
        flags.extend(("--vram-headroom", headroom))
    env = {
        "COMFYUI_ENABLE_MIOPEN": "0",
        "FLASH_ATTENTION_TRITON_AMD_ENABLE": "TRUE",
        "TORCH_ROCM_AOTRITON_ENABLE_EXPERIMENTAL": "1",
        "MIOPEN_FIND_ENFORCE": "1",
        "MIOPEN_FIND_MODE": "2",
        "MIOPEN_DEBUG_DISABLE_FIND_DB": "0",
        "MIOPEN_SEARCH_CUTOFF": "1",
        "MIOPEN_ENABLE_LOGGING": "0",
        "MIOPEN_LOG_LEVEL": "0",
        "MIOPEN_ENABLE_LOGGING_CMD": "0",
        "TRITON_PRINT_AUTOTUNING": "0",
        "TRITON_CACHE_AUTOTUNING": "0",
        "PYTHONUTF8": "1",
        "PYTHONNOUSERSITE": "1",
    }
    if settings.get("FA_AUTOTUNE") in {"0", "1"}:
        env["FLASH_ATTENTION_TRITON_AMD_AUTOTUNE"] = "TRUE" if settings["FA_AUTOTUNE"] == "1" else "FALSE"
    return flags, env


def check_ports(port: int, *, socket_factory: SocketFactory | None = None) -> None:
    make_socket = socket.socket if socket_factory is None else socket_factory
    for candidate in {base_cfg.COMFYUI_PORT, port}:
        with make_socket() as connection:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                connection.bind(("127.0.0.1", candidate))
            except OSError as error:
                raise RuntimeError(f"Cannot reserve localhost port {candidate}: {error}") from error


def wait_object_info(base: str, process: subprocess.Popen[bytes]) -> dict[str, Any]:
    """Startup wait on the shared bounded wait.

    Heartbeat instead of 180 silent seconds. Process exit ends it at once, and a refused bind
    (Win32 10013) or an unexpected status fails loudly instead of polling to the deadline. The
    payload is the /object_info document, kept for the generation calls that follow.
    """
    payload: dict[str, Any] = {}

    def ready() -> bool:
        try:
            response = requests.get(base + "/object_info", timeout=3)
        except requests.ConnectionError as error:
            if isinstance(error.__cause__, OSError) and getattr(error.__cause__, "winerror", None) == 10013:
                raise RuntimeError("ComfyUI port refused the bind (Win32 10013); inspect the server log") from error
            return False
        except requests.Timeout:
            return False
        response.raise_for_status()
        payload.update(response.json())
        return True

    wait_ready(ready, 180, label="ComfyUI startup", process=process, interval=1)
    return payload


async def _submit_prompt(session: aiohttp.ClientSession, base: str, graph: dict[str, Any], client: str) -> str:
    async with session.post(base + "/prompt", json={"prompt": graph, "client_id": client}) as response:
        submitted = await response.json()
        if not isinstance(submitted, dict):
            raise ValueError("Expected a JSON object")
        if response.status != 200:
            raise RuntimeError(f"Workflow rejected: {submitted}")
    return submitted["prompt_id"]


class _StageTracker:
    """Per-node durations accumulated from ComfyUI `executing` events."""

    def __init__(self) -> None:
        self.active: str | None = None
        self.started = 0.0
        self.stages: dict[str, float] = {}

    def executing(
        self,
        data: dict[str, Any],
        now: float,
        graph: dict[str, Any],
        bar: tqdm[Any],
        monitor: gpu_memory.GpuMemoryMonitor | None,
    ) -> bool:
        """Charge the previous node, describe the new one, and report whether execution ended."""
        if self.active is not None:
            self.stages[self.active] = self.stages.get(self.active, 0) + now - self.started
        self.active = data["node"]
        if monitor is not None:
            monitor.stage = "complete" if self.active is None else graph[str(self.active)]["class_type"]
        self.started = now
        if self.active is None:
            return True
        bar.set_description(graph[str(self.active)]["class_type"])
        return False


async def _consume_events(
    ws: aiohttp.ClientWebSocketResponse,
    log: TextIO,
    bar: tqdm[Any],
    graph: dict[str, Any],
    prompt_id: str,
    timeout: float,
    started: float,
    monitor: gpu_memory.GpuMemoryMonitor | None,
    *,
    progress_node: str = "18",
) -> dict[str, float]:
    tracker = _StageTracker()
    tracker.started = started
    async with asyncio.timeout(timeout):
        while True:
            message = await ws.receive(timeout=timeout)
            if message.type == aiohttp.WSMsgType.BINARY:
                continue
            if message.type != aiohttp.WSMsgType.TEXT:
                raise RuntimeError(f"ComfyUI websocket closed: {message.type}")
            event = json.loads(message.data)
            if not isinstance(event, dict):
                raise ValueError("Expected a JSON object")
            data = event.get("data", {})
            if data.get("prompt_id") not in (None, prompt_id):
                continue
            now = time.monotonic()
            log.write(json.dumps({"seconds": now - started, **event}) + "\n")
            log.flush()
            if event["type"] in {"execution_error", "execution_interrupted"}:
                raise RuntimeError(f"ComfyUI execution failed: {data}")
            if event["type"] == "executing" and tracker.executing(data, now, graph, bar, monitor):
                break
            if event["type"] == "progress" and str(data.get("node", tracker.active)) == progress_node:
                bar.total = data["max"]
                bar.update(max(0, data["value"] - bar.n))
    return tracker.stages


async def _fetch_history(session: aiohttp.ClientSession, base: str, prompt_id: str) -> dict[str, Any]:
    async with session.get(base + "/history/" + prompt_id) as response:
        response.raise_for_status()
        return await response.json()


async def generate_workflow(
    session: aiohttp.ClientSession,
    base: str,
    graph: dict[str, Any],
    paths: RunPaths,
    label: str,
    timeout: float,
    monitor: gpu_memory.GpuMemoryMonitor | None = None,
    *,
    progress_total: int = 8,
    progress_node: str = "18",
    sampler_node: str = "18",
    decode_node_ids: tuple[str, ...] | None = None,
    progress_factory: ProgressFactory | None = None,
) -> dict[str, Any]:
    make_progress = tqdm if progress_factory is None else progress_factory
    client = uuid.uuid4().hex
    events = paths.logs / f"{label}-events.jsonl"
    started = time.monotonic()
    async with session.ws_connect(base + "/ws?clientId=" + client, max_msg_size=32 * 1024 * 1024) as ws:
        prompt_id = await _submit_prompt(session, base, graph, client)
        with (
            events.open("w", encoding="utf-8") as log,
            make_progress(
                total=progress_total, desc="Sampling", ascii=True, unit="step", position=1, leave=False
            ) as bar,
        ):
            stages = await _consume_events(
                ws, log, bar, graph, prompt_id, timeout, started, monitor, progress_node=progress_node
            )
    history = await _fetch_history(session, base, prompt_id)
    (paths.artifacts / f"{label}-history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")
    entry = history[prompt_id]
    if entry["status"]["status_str"] != "success" or not entry["outputs"]:
        raise RuntimeError(f"No successful video output: {entry}")
    if decode_node_ids is None:
        video_decode_seconds = sum(
            stages.get(key, 0) for key, node in graph.items() if node["class_type"] in {"VAEDecode", "VAEDecodeTiled"}
        )
    else:
        video_decode_seconds = sum(stages.get(key, 0.0) for key in decode_node_ids)
    return {
        "label": label,
        "seconds": time.monotonic() - started,
        "sampler_seconds": stages.get(sampler_node),
        "video_decode_seconds": video_decode_seconds,
        "node_seconds": stages,
        "outputs": entry["outputs"],
    }


def server_env(python: Path, comfy: Path, overrides: dict[str, str]) -> dict[str, str]:
    env = {
        **os.environ,
        **overrides,
        "PYTORCH_TUNABLEOP_CACHE_DIR": str(comfy / "tunableop-cache"),
        "TRITON_CACHE_DIR": str(comfy / "triton-cache"),
    }
    venv_bin = python.parent / platform_api.VENV_DIRECTORY_NAME
    env["PATH"] = str(python.parent) + os.pathsep + str(venv_bin) + os.pathsep + env["PATH"]
    return env


def rocm_sdk_env(comfy: Path, python: Path, env: dict[str, str], server_log: BinaryIO) -> None:
    subprocess.run(
        [str(python), "-m", "rocm_sdk", "init"],
        cwd=comfy,
        env=env,
        stdout=server_log,
        stderr=subprocess.STDOUT,
        check=True,
    )
    sdk = subprocess.check_output(
        [str(python), "-m", "rocm_sdk", "path", "--root"], cwd=comfy, env=env, text=True
    ).strip()
    env.update(HIP_PATH=sdk, ROCM_PATH=sdk)


def launch_process(
    comfy: Path, command: list[str], env: dict[str, str], server_log: BinaryIO
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(command, cwd=comfy, env=env, stdout=server_log, stderr=subprocess.STDOUT)


def stop_process(process: subprocess.Popen[bytes]) -> None:
    launch_util.stop_process(process, "ComfyUI", timeout=20)


async def run_repeats(
    args: argparse.Namespace,
    paths: RunPaths,
    results: list[dict[str, Any]],
    metadata: dict[str, Any],
    process: subprocess.Popen[bytes],
    startup_seconds: float,
    label: str,
    generate: Callable[[str, gpu_memory.GpuMemoryMonitor], Awaitable[dict[str, Any]]],
    report: Callable[[str, dict[str, Any], str], None],
) -> None:
    for repeat in range(args.repeat):
        clip_label = f"{label}-r{repeat + 1}"
        monitor = gpu_memory.GpuMemoryMonitor(
            process.pid, paths.logs / f"{clip_label}-vram.jsonl", enabled=not args.no_vram_monitor
        )
        resource_stop, resource_samples, resource_thread = start_process_resources(
            process, process.pid, lambda monitor=monitor: monitor.stage
        )
        try:
            with monitor:
                with workflow_timing() as timing:
                    result = await generate(clip_label, monitor)
                result.update(timing)
                if repeat == 0:
                    result["model_load_and_first_workflow_seconds"] = timing["workflow_seconds"]
        finally:
            stop_resource_watcher(resource_stop, resource_thread)
            vram = monitor.summary()
            resources = summarize_resources(resource_samples)
            (paths.logs / f"{clip_label}-resources.json").write_text(
                json.dumps(resource_samples, indent=2) + "\n", encoding="utf-8"
            )
            (paths.artifacts / f"{clip_label}-resources.json").write_text(
                json.dumps(resources, indent=2) + "\n", encoding="utf-8"
            )
            (paths.artifacts / f"{clip_label}-vram.json").write_text(json.dumps(vram, indent=2), encoding="utf-8")
        result["vram"] = vram
        result["resources"] = resources
        results.append({**metadata, **result, "startup_seconds": startup_seconds, "repeat": repeat + 1})
        write_results(paths, results)
        peak_mb = vram["peak_process_used_mb"]
        memory_note = (
            f"sampled GPU VRAM peak {peak_mb / 1024:.2f} GiB" if peak_mb is not None else f"VRAM {vram['status']}"
        )
        report(clip_label, result, memory_note)
