"""Inspect Drama 3 placement and compare isolated Vulkan/official ROCm CPU-expert offload."""

import argparse
import functools
import hashlib
import http.server
import json
import re
import struct
import subprocess
import threading
import time
import traceback
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

import requests

from scripts.benchmarks.shared.audio_reader import AudioReader
from scripts.benchmarks.shared.backends import listening
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.resources import snapshot_dict
from scripts.benchmarks.speech.asr.audiocpp_runtime import BUILDS, SERVER_BACKENDS, health, provenance, wait_for_health
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.models.gguf_metadata import read_str, skip_value
from scripts.config.speech.both.audiocpp import server as audio_cfg
from scripts.launchers import launch_util
from scripts.launchers.proxy_restart import OwnedBackendLifecycle, ProxyRestartController, reload_proxy_configuration
from scripts.launchers.runtime.gpu_memory import GpuMemoryMonitor
from scripts.launchers.runtime.resources import start_process_resources, stop_resource_watcher, summarize_resources
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog
from scripts.launchers.speech.both.audiocpp.audiocpp_proxy import transform
from scripts.launchers.speech.both.audiocpp.tts_proxy import run_tts_json_proxy
from scripts.shared import consent
from scripts.shared.execution_context import require_native_execution
from scripts.shared.progress import progress

MODEL_ID = speech_cfg.AudiocppModel.FISH_DRAMA3_Q2.value
MODEL = model_cfg.path(MODEL_ID)
PORT = 18884


def _gguf_header(stream) -> tuple[int, int, list[str]]:
    if stream.read(4) != b"GGUF":
        raise ValueError("Expected GGUF")
    version, count, metadata_count = struct.unpack("<IQQ", stream.read(20))
    if version not in (2, 3):
        raise ValueError(f"Unsupported GGUF version {version}")
    alignment = 32
    original_names: list[str] = []
    for _ in range(metadata_count):
        key = read_str(stream)
        kind = struct.unpack("<I", stream.read(4))[0]
        if key == "general.alignment" and kind == 4:
            alignment = struct.unpack("<I", stream.read(4))[0]
        elif key == "audiocpp.tensor_names" and kind == 9:
            element_kind, length = struct.unpack("<IQ", stream.read(12))
            if element_kind != 8:
                raise ValueError("Expected string tensor names")
            original_names = [read_str(stream) for _ in range(length)]
        else:
            skip_value(stream, kind)
    return count, alignment, original_names


def _gguf_tensors(stream, count: int, original_names: list[str]) -> list[tuple[int, str]]:
    tensors: list[tuple[int, str]] = []
    for _ in range(count):
        name = read_str(stream)
        if name.startswith("_audiocpp."):
            name = original_names[int(name.split(".")[1])]
        dimensions = struct.unpack("<I", stream.read(4))[0]
        stream.seek(dimensions * 8 + 4, 1)
        tensors.append((struct.unpack("<Q", stream.read(8))[0], name))
    tensors.sort()
    return tensors


def _expert_bytes(tensors: list[tuple[int, str]], total: int) -> list[int]:
    experts = [0] * 40
    for index, (offset, name) in enumerate(tensors):
        end = tensors[index + 1][0] if index + 1 < len(tensors) else total
        match = re.search(r"layers\.(\d+)\.mlp\.experts\.", name)
        if match:
            experts[int(match[1])] += end - offset
    if not all(experts):
        raise ValueError("Expected routed expert banks in each of 40 layers")
    return experts


def weight_estimates() -> dict[str, Any]:
    """Tensor offsets include alignment padding. Do not read tensor payloads."""
    with MODEL.open("rb") as stream:
        count, alignment, original_names = _gguf_header(stream)
        tensors = _gguf_tensors(stream, count, original_names)
        data_start = (stream.tell() + alignment - 1) // alignment * alignment
    total = MODEL.stat().st_size - data_start
    experts = _expert_bytes(tensors, total)
    return {
        "model": str(MODEL),
        "file_bytes": MODEL.stat().st_size,
        "tensor_bytes_with_padding": total,
        "expert_bytes_by_layer": experts,
        "note": "Weight storage only; excludes KV cache, graphs, scratch, driver and other applications. Runtime storage "
        "can differ.",
        "placements": [
            {
                "cpu_expert_layers": layers,
                "cpu_weight_gib": sum(experts[:layers]) / 2**30,
                "gpu_weight_gib": (total - sum(experts[:layers])) / 2**30,
                "whole_weight_cpu_fraction": sum(experts[:layers]) / total,
            }
            for layers in (0, 8, 16, 24, 32, 36, 40)
        ],
    }


def _server_config(layers: int, path: Path, backend: str = "vulkan") -> None:
    path.write_text(
        json.dumps(
            {
                "host": "127.0.0.1",
                "backend": backend,
                "device": 0,
                "lazy_load": True,
                "models": [
                    {
                        "id": MODEL_ID,
                        "family": "fish_drama3",
                        "path": str(MODEL),
                        "task": "tts",
                        "mode": "streaming",
                        "session_options": {
                            "fish_drama3.cpu_expert_layers": layers,
                            "fish_drama3.context_length": 2048,
                        },
                        "default_request_options": {"max_tokens": 500},
                    }
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _measure(
    timeout: float, path: Path, text: str = "A quick test of Drama Three.", max_tokens: int = 160
) -> dict[str, Any]:
    reference = audiocpp_catalog.resolve_voice_ref(speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value)
    if reference is None:
        raise FileNotFoundError("Drama 3 requires an installed voice reference")
    payload = {
        "model": MODEL_ID,
        "input": text,
        "voice_ref": reference[0],
        "reference_text": reference[1],
        "stream": True,
        "stream_format": "sse",
        "response_format": "pcm",
        "options": {"seed": "123", "max_tokens": str(max_tokens), "text_chunk_size": "2000"},
    }
    reader = AudioReader("sse", 44100)
    started = time.perf_counter()
    first_audio = None
    arrivals = []
    with requests.post(
        f"http://127.0.0.1:{PORT}/v1/audio/speech", json=payload, timeout=timeout, stream=True
    ) as response:
        response.raise_for_status()
        if response.headers.get("Content-Type", "").split(";")[0] != "text/event-stream":
            raise RuntimeError(f"Expected SSE, received {response.headers}")
        for chunk in response.iter_content(8192):
            added = reader.feed(chunk)
            if added:
                arrival = time.perf_counter() - started
                arrivals.append({"arrival_s": arrival, "audio_s": added / (reader.rate * 2)})
                if first_audio is None:
                    first_audio = arrival
            if time.perf_counter() - started > timeout:
                raise TimeoutError("Drama 3 request exceeded total request budget")
    reader.finish()
    elapsed = time.perf_counter() - started
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, reader.rate, 0, "NONE", "not compressed"))
        wav.writeframes(reader.pcm)
    duration = len(reader.pcm) / (reader.rate * 2)
    return {
        "request": payload,
        "first_audio_s": first_audio,
        "elapsed_s": elapsed,
        "audio_s": duration,
        "rtf": elapsed / duration,
        "audio_seconds_per_second": duration / elapsed,
        "arrivals": arrivals,
        "wav": str(path),
    }


def run_case(
    layers: int,
    run: RunPaths,
    timeout: float,
    text: str,
    max_tokens: int,
    label: str | None = None,
    monitor: GpuMemoryMonitor | None = None,
    build: str = "vulkan",
) -> dict[str, Any]:
    if listening(PORT):
        raise RuntimeError(f"Test port {PORT} occupied; refusing to replace service")
    label = label or f"cpu-{layers}"
    config = run.temp / f"server-{label}.json"
    _server_config(layers, config, SERVER_BACKENDS[build])
    speech_cfg.AUDIOCPP_SERVICE.model = MODEL_ID
    speech_cfg.AUDIOCPP_SERVICE.port = PORT
    speech_cfg.AUDIOCPP_SERVICE.voice = ""
    speech_cfg.AUDIOCPP_SERVICE.streaming.pcm_sample_rate = 44100
    exe = BUILDS[build]
    result: dict[str, Any] = {
        "build": build,
        "provenance": provenance(build),
        "cpu_expert_layers": layers,
        "execution_context": require_native_execution("Drama 3"),
    }
    result["baseline"] = snapshot_dict()
    started = time.perf_counter()
    with (run.logs / f"server-{label}.log").open("wb") as log:
        process = _spawn_server(exe, config, log)
        launch_util.assign_process_to_job(process.pid)
        result["process_id"] = process.pid
        monitor = monitor or GpuMemoryMonitor(process.pid, run.logs / f"vram-{label}.jsonl")
        monitor.pid = process.pid
        resource_stop, resource_samples, resource_thread = start_process_resources(
            process, process.pid, lambda: monitor.stage
        )
        watchdog = threading.Timer(240, lambda: launch_util.kill_process_tree(process.pid))
        watchdog.start()
        try:
            with monitor:
                monitor.stage = "startup"
                wait_for_health(PORT, process)
                result["startup_s"] = time.perf_counter() - started
                for stage in progress(("warmup", "request"), "stage"):
                    monitor.stage = stage
                    result[stage] = (
                        _measure(timeout, run.artifacts / f"{label}-{stage}.wav")
                        if stage == "warmup"
                        else _measure(timeout, run.artifacts / f"{label}-{stage}.wav", text, max_tokens)
                    )
                    result[f"{stage}_memory"] = snapshot_dict(process.pid)
        except Exception:
            result["error"] = traceback.format_exc()
            print(result["error"], flush=True)
        finally:
            watchdog.cancel()
            stop_resource_watcher(resource_stop, resource_thread)
            launch_util.stop_process(process, f"audiocpp {label}", timeout=20)
            result["memory"] = monitor.summary()
            result["resources"] = summarize_resources(resource_samples)
            (run.logs / f"resources-{label}.json").write_text(
                json.dumps(resource_samples, indent=2) + "\n", encoding="utf-8"
            )
    return result


def _interactive_config(run: RunPaths, layers: int) -> tuple[Path, Path]:
    config = run.temp / "server-interactive.json"
    source = Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"])
    settings = audio_cfg.read(source)
    for model in settings["models"]:
        if model["id"] == speech_cfg.AudiocppModel.BREEZE_TTS.value:
            model["mode"] = "streaming"
        if model["id"] == MODEL_ID:
            model["session_options"]["fish_drama3.cpu_expert_layers"] = layers
    config.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    base_cfg.AUDIOCPP_SERVER_ARGS["config"] = str(config)
    speech_cfg.AUDIOCPP_SERVICE.model = speech_cfg.AudiocppModel.BREEZE_TTS.value
    speech_cfg.AUDIOCPP_SERVICE.port = 8888
    speech_cfg.AUDIOCPP_SERVICE.streaming.pcm_sample_rate = 24000
    return config, source


def _spawn_server(exe: Path, config: Path, log) -> subprocess.Popen[Any]:
    return subprocess.Popen(
        [str(exe), "--config", str(config), "--port", str(PORT), "--threads", "8", "--no-ui"],
        cwd=str(exe.parent),
        stdout=log,
        stderr=subprocess.STDOUT,
    )


if TYPE_CHECKING:
    from scripts.launchers.proxy_restart import OwnedBackendLifecycle


def _lifecycle(
    process: subprocess.Popen[bytes], exe: Path, config: Path, source: Path, log: BinaryIO, monitor: GpuMemoryMonitor
) -> "OwnedBackendLifecycle":

    def prepare_backend() -> None:
        updated = audio_cfg.read(source)
        for model in updated["models"]:
            if model["id"] == speech_cfg.AudiocppModel.BREEZE_TTS.value:
                model["mode"] = "streaming"
        config.write_text(json.dumps(updated, indent=2), encoding="utf-8")

    def start_backend():
        started = _spawn_server(exe, config, log)
        monitor.pid = started.pid
        monitor.stage = f"interactive-pid-{started.pid}"
        return started

    return OwnedBackendLifecycle(process, start_backend, f"http://127.0.0.1:{PORT}/health", prepare_backend)


def _reload_settings(config: Path) -> None:

    reload_proxy_configuration(speech_cfg.AUDIOCPP_SERVICE, "AUDIOCPP_SERVICE")
    base_cfg.AUDIOCPP_SERVER_ARGS["config"] = str(config)


def _page_server() -> http.server.ThreadingHTTPServer:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(project_cfg.SCRIPTS_DIR))
    return http.server.ThreadingHTTPServer(("127.0.0.1", 18886), handler)


def _serve(layers: int, run: RunPaths) -> None:
    """Lazy loading keeps unselected catalog models unloaded."""
    if any(listening(port) for port in (8888, 18886, PORT)):
        raise RuntimeError("Audio proxy/test port occupied; reuse or stop the existing session explicitly")
    config, source = _interactive_config(run, layers)
    exe = project_cfg.AUDIOCPP_SERVER_EXE
    with (run.logs / "server-interactive.log").open("wb") as log:
        process = _spawn_server(exe, config, log)
        lifecycle = None
        try:
            wait_for_health(PORT, process)
            monitor = GpuMemoryMonitor(process.pid, run.logs / "vram-interactive.jsonl")
            lifecycle = _lifecycle(process, exe, config, source, log, monitor)
            controller = ProxyRestartController(
                {"backend": lifecycle.restart, "proxy": functools.partial(_reload_settings, config)},
                {
                    "backend": [source, Path(base_cfg.__file__), Path(speech_cfg.__file__)],
                    "proxy": [Path(base_cfg.__file__), Path(speech_cfg.__file__)],
                },
            )
            page_server = _page_server()
            threading.Thread(target=page_server.serve_forever, daemon=True).start()
            with monitor:
                print(f"[OK] Audio HTML proxy on http://127.0.0.1:8888; Drama CPU expert layers={layers}", flush=True)
                print("[OK] Test page: http://127.0.0.1:8888/fullstacktest/", flush=True)
                try:
                    run_tts_json_proxy(
                        speech_cfg.AUDIOCPP_SERVICE,
                        f"http://127.0.0.1:{PORT}",
                        transform,
                        restart_controller=controller,
                    )
                finally:
                    page_server.shutdown()
                    page_server.server_close()
        finally:
            if lifecycle is not None:
                process = lifecycle.process
            launch_util.stop_process(process, "audiocpp", timeout=20)


def _case_label(build: str, layers: int) -> str:
    suffix = "max-vram" if layers == 0 else "min-vram" if layers == 40 else f"cpu-{layers}"
    return f"{build}-{suffix}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layers", nargs="+", type=int, choices=range(0, 41), default=[0, 40])
    parser.add_argument("--build", nargs="+", choices=("vulkan", "rocm-release"), default=["vulkan"])
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--request-timeout", type=float, default=100)
    parser.add_argument("--text", default="A quick test of Drama Three.")
    parser.add_argument("--max-tokens", type=int, default=160)
    args = parser.parse_args()
    run = BenchmarkPaths(__file__).new_run()
    estimates = weight_estimates()
    (run.artifacts / "weight-estimates.json").write_text(json.dumps(estimates, indent=2), encoding="utf-8")
    print(json.dumps(estimates["placements"], indent=2), flush=True)
    print(f"[INFO] Evidence: {run.root}", flush=True)
    if args.inspect:
        return 0
    context = require_native_execution("Drama 3 offload experiment")
    print(json.dumps(context), flush=True)
    print(json.dumps({f"health_{port}": health(port) for port in (8888, 8889, PORT)}), flush=True)
    if args.serve:
        if args.build != ["vulkan"]:
            parser.error("Interactive serve uses the default Vulkan launcher; --build selects measured runs only")
        _serve(args.layers[0], run)
        return 0
    started = time.perf_counter()
    with MODEL.open("rb") as source:
        model_hash = hashlib.file_digest(source, "sha256").hexdigest()
    results = []
    for build in args.build:
        for layers in args.layers:
            result = run_case(
                layers,
                run,
                args.request_timeout,
                args.text,
                args.max_tokens,
                label=_case_label(build, layers),
                build=build,
            )
            results.append(result)
            (run.artifacts / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
            if result.get("error"):
                break
    run.write_report(
        {
            "name": "Drama 3 backend / CPU expert offload",
            "category": "probes",
            "status": "failed" if any(r.get("error") for r in results) else "completed",
            "reasoning": "Fixed-text streaming screen with separate short warmup; inspect saved WAVs for quality.",
            "execution_context": context,
            "total_seconds": time.perf_counter() - started,
            "model_sha256": model_hash,
        }
    )
    return 1 if any(r.get("error") for r in results) else 0


if __name__ == "__main__":
    consent.require(BENCHMARK_SECONDS)
    raise SystemExit(main())
