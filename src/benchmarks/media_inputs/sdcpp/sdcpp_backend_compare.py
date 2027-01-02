"""Bounded same-release sd.cpp ROCm/Vulkan server comparison."""

import argparse
import base64
import hashlib
import io
import json
import os
import statistics
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil
import requests
from PIL import Image

from src.benchmarks.shared.backends import listening
from src.benchmarks.shared.benchmark import BENCHMARK_SECONDS, BenchmarkLifecycle
from src.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from src.benchmarks.shared.reporting import report_run
from src.benchmarks.shared.resources import BenchmarkResources
from src.config import launcher_base as base_cfg
from src.config import launcher_speech as speech_cfg
from src.config import project_config as project_cfg
from src.config.models import api as model_cfg
from src.config.models.packages import package_for_member
from src.launchers import launch_util
from src.launchers.runtime.resources import summarize_resources, watch_resources
from src.launchers.sdcpp import server as sdcpp
from src.launchers.shared.services.vram_estimate import _summary_peak_mb, record_vram_measurement
from src.shared import consent
from src.shared.execution_context import require_native_execution
from src.shared.io.json_values import object_value
from src.shared.processes import ready_url
from src.shared.wait import http_ready, wait_ready

PORT = 18889
ArmRunner = Callable[[RunPaths], dict[str, Any]]
PROMPT = (
    "A small wooden cabin beside a calm mountain lake, pine trees, morning sunlight, detailed landscape, no people."
)


def default_model_id() -> str:
    """The catalog package id for sd.cpp's configured default image model."""
    path = Path(base_cfg.SDCPP_MODELS[str(base_cfg.SDCPP_SERVICE.model)])
    label = model_cfg.label_for_path(path)
    if label:
        return package_for_member(label) or label
    return str(base_cfg.SDCPP_SERVICE.model)


def comparison_arguments(description: str | None, arms: list[str], argv: list[str] | None = None) -> argparse.Namespace:
    """The shared CLI arguments for one backend comparison benchmark."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--arm", action="append", choices=arms, help="run only this arm (repeatable)")
    parser.add_argument("--resume", help="reuse completed arms from this existing run folder")
    consent.flag(parser)
    return parser.parse_args(argv)


def comparison_output(args: argparse.Namespace, source_file: str) -> RunPaths:
    """Open the resumed output folder or create a new benchmark run."""
    output = RunPaths(Path(args.resume).resolve()) if args.resume else BenchmarkPaths(source_file).new_run()
    if args.resume:
        output.create()
    print(f"[OUTPUT] {output.root}", flush=True)
    return output


def subprocess_environment(build: str, directory: Path) -> dict[str, str]:
    """Build an sd.cpp subprocess environment with the selected build's DLL folder first on PATH."""
    env = os.environ.copy()
    paths = [str(directory)]
    if build == "rocm":
        paths.append(str(project_cfg.ROCM_SDK_BIN_DIR))
    env["PATH"] = os.pathsep.join([*paths, env.get("PATH", "")])
    env.pop("PYTHONHOME", None)
    return env


def _run_samples(
    result: dict[str, Any], name: str, lifecycle: BenchmarkLifecycle, measured: Callable[[int], dict[str, Any]]
) -> None:
    for index in range(2):
        row, timing = lifecycle.measure(lambda index=index: measured(index))
        row.update(timing)
        result["samples"].append(row)
        print(f"[{name}] measured {index + 1}/2: {row['seconds']:.2f}s", flush=True)
    result["median_seconds"] = statistics.median(row["seconds"] for row in result["samples"])
    result["status"] = "completed"
    result["benchmark"] = lifecycle.record()


def request_body(prompt: str = PROMPT) -> dict[str, Any]:
    defaults = speech_cfg.SDCPP_REQUEST_DEFAULTS
    native = {
        "negative_prompt": defaults.get("negative_prompt", ""),
        "clip_skip": defaults["clip_skip"],
        "seed": 42,
        "sample_params": {
            "sample_method": defaults["sampler_name"],
            "sample_steps": defaults["steps"],
            "guidance": {"txt_cfg": defaults["cfg_scale"]},
        },
    }
    return {
        "prompt": prompt + " <sd_cpp_extra_args>" + json.dumps(native) + "</sd_cpp_extra_args>",
        "size": f"{defaults['width']}x{defaults['height']}",
        "n": 1,
        "response_format": "b64_json",
    }


def image_request(body: dict[str, Any], path, timeout: float) -> dict[str, Any]:

    start = time.perf_counter()
    response = requests.post(f"http://127.0.0.1:{PORT}/v1/images/generations", json=body, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    seconds = time.perf_counter() - start
    image = base64.b64decode(payload["data"][0]["b64_json"], validate=True)
    with Image.open(io.BytesIO(image)) as picture:
        picture.load()
        dimensions = picture.size
        if dimensions != (speech_cfg.SDCPP_REQUEST_DEFAULTS["width"], speech_cfg.SDCPP_REQUEST_DEFAULTS["height"]):
            raise ValueError(f"Unexpected image size: {dimensions}")
    path.write_bytes(image)
    return {
        "seconds": seconds,
        "dimensions": dimensions,
        "image": str(path),
        "sha256": hashlib.sha256(image).hexdigest(),
    }


def _launch_context(build: str, extra_args: tuple[str, ...]) -> tuple[Path, list[str], dict[str, str]]:
    """Return the build directory, server command and environment for one backend."""
    directory = sdcpp.build_dir(build)
    command = [
        str(directory / project_cfg.exe_name("sd-server")),
        *launch_util.build_cli_args(base_cfg.SDCPP_SERVER_ARGS),
        "--listen-ip",
        "127.0.0.1",
        "--listen-port",
        str(PORT),
        "--rng",
        "cpu",
        "--threads",
        "8",
        *extra_args,
    ]
    return directory, command, subprocess_environment(build, directory)


def await_ready(process: subprocess.Popen[bytes], deadline: float) -> None:
    """Wait for the server to answer readiness. Raise on early exit or startup timeout."""

    wait_ready(
        lambda: http_ready(ready_url("sdcpp", PORT)),
        max(0.0, min(deadline - time.monotonic(), 90)),
        label="sdcpp",
        process=process,
        interval=0.5,
    )


def _finalize_resources(
    result: dict[str, Any], samples: list[dict[str, Any]], output: RunPaths, started: float
) -> None:
    """Fold the sampled RAM rows and the total runtime into the run result."""
    result["ram"] = {
        "minimum_available_gib": min((s["available_gib"] for s in samples), default=None),
        "peak_process_rss_bytes": max((s["process_rss_bytes"] or 0 for s in samples), default=None),
        "aborted": any(s.get("abort") for s in samples),
    }
    result["resources"] = summarize_resources(samples)
    (output.logs / "resources.json").write_text(json.dumps(samples, indent=2))
    result["total_seconds"] = time.perf_counter() - started


def run_server_arm(
    name: str,
    output: RunPaths,
    context: dict[str, Any],
    deadline: float,
    command: list[str],
    cwd: Path,
    env: dict[str, str],
    ready: Callable[[subprocess.Popen[bytes], float], None],
    warmup: Callable[[], dict[str, Any]],
    measured: Callable[[int], dict[str, Any]],
    extra: dict[str, Any] | None = None,
    request: dict[str, Any] | None = None,
    fast_adapter_sampling: bool = False,
    warmup_budget_seconds: float | None = None,
    record_target: tuple[str, str, str] | None = None,
) -> dict[str, Any]:
    """One server arm end to end: process, VRAM watch, warmup, measured repetitions, cleanup."""
    result: dict[str, Any] = {"build": name, "command": command, "samples": [], "status": "running"}
    if extra:
        result.update(extra)
    if request is not None:
        result["request"] = request
    samples, stop = [], threading.Event()
    started = time.perf_counter()
    with (
        (output.logs / "server.log").open("wb") as log,
        BenchmarkResources(output, context, fast_adapter_sampling=fast_adapter_sampling) as vram,
    ):
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
        watcher = threading.Thread(
            target=watch_resources, args=(process, stop, samples, deadline, lambda: vram.stage, started), daemon=True
        )
        watcher.start()
        try:
            vram.watch_backend(name, [process.pid])
            ready(process, deadline)
            result["startup_seconds"] = time.perf_counter() - started
            lifecycle = BenchmarkLifecycle(lambda: f"{process.pid}:{name}" if process.poll() is None else "")
            lifecycle.adopt_prepared(result["startup_seconds"])
            vram.stage = "warmup"
            lifecycle.warmup(lambda: result.update(warmup=warmup()), includes_model_load=True)
            _check_warmup_budget(result, name, warmup_budget_seconds)
            vram.stage = "measured"
            _run_samples(result, name, lifecycle, measured)
        except Exception as error:
            result["status"], result["error"] = "failed", str(error)
        finally:
            vram.stage = "cleanup"
            stop.set()
            watcher.join(timeout=5)
            if process.poll() is None:
                launch_util.kill_process_tree(process.pid)
            process.wait(timeout=15)
            _finalize_resources(result, samples, output, started)
    if record_target is not None:
        _record_generation(output, record_target)
    (output.artifacts / "results.json").write_text(json.dumps(result, indent=2))
    return result


def _peak_across_processes(processes: list[dict[str, Any]], *stages: str) -> float | None:
    values = []
    for process in processes:
        value = _summary_peak_mb(process, *stages)
        if value is not None:
            values.append(value)
    return max(values) if values else None


def _record_generation(output: RunPaths, record: tuple[str, str, str], *, store_path: Path | None = None) -> None:
    path = output.artifacts / "resources.json"
    if not path.is_file():
        return
    payload = object_value(json.loads(path.read_text(encoding="utf-8")), str(path))
    vram = object_value(payload.get("vram", {}), f"{path}: vram")
    backends = object_value(vram.get("backends", {}), f"{path}: vram.backends")
    processes: list[dict[str, Any]] = []
    for backend_row in backends.values():
        if not isinstance(backend_row, dict):
            continue
        rows = backend_row.get("processes", [])
        if isinstance(rows, list):
            processes.extend(process for process in rows if isinstance(process, dict))
    peaks = [
        float(process["peak_process_used_mb"])
        for process in processes
        if process.get("peak_process_used_mb") is not None
    ]
    adapter = vram.get("adapter")
    adapter_peak = adapter.get("peak_total_used_mb") if isinstance(adapter, dict) else None
    if not peaks and adapter_peak is None:
        return
    process_peak = max(peaks) if peaks else None
    load_peak = _peak_across_processes(processes, "startup", "ready", "warmup")
    request_peak = _peak_across_processes(processes, "measured")
    if load_peak is None:
        load_peak = process_peak
    if request_peak is None:
        request_peak = process_peak
    samples = max((int(process.get("samples", 0)) for process in processes), default=0)
    gpu_source = adapter.get("source") if isinstance(adapter, dict) else None
    resources = payload.get("host")
    record_vram_measurement(
        record[0],
        record[1],
        "image",
        load_peak_mb=load_peak,
        request_peak_mb=request_peak,
        process_peak_mb=process_peak,
        adapter_peak_mb=adapter_peak if isinstance(adapter_peak, (int, float)) else None,
        samples=samples,
        gpu_source=str(gpu_source) if gpu_source else None,
        source=str(output.root.parent / "artifacts" / "report.json"),
        source_kind="image_backend_compare",
        resources=resources if isinstance(resources, dict) else None,
        build=record[2],
        path=store_path,
    )


def _check_warmup_budget(result: dict[str, Any], name: str, budget: float | None) -> None:
    """The warmup is the probe rep: a blowout means broken settings, so stop before measured reps."""
    if budget is None:
        return
    seconds = (result.get("warmup") or {}).get("seconds")
    if isinstance(seconds, (int, float)) and seconds > budget:
        raise RuntimeError(
            f"{name} probe took {seconds:.1f}s over the {budget:.0f}s warmup budget; fix settings before a full run"
        )


def run_cli_arm(
    name: str,
    output: RunPaths,
    context: dict[str, Any],
    warmup: Callable[[int, Path, BenchmarkResources], dict[str, Any]],
    measured: Callable[[int, Path, BenchmarkResources], dict[str, Any]],
    warmup_budget_seconds: float | None = None,
    resource_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """One one-shot CLI arm: a fresh process per repetition, model load included every time."""
    result: dict[str, Any] = {"build": name, "samples": [], "status": "running"}
    started = time.perf_counter()
    resource_cls = BenchmarkResources if resource_factory is None else resource_factory
    with resource_cls(output, context) as vram:
        try:
            lifecycle = BenchmarkLifecycle(lambda: f"sd-cli:{name}")
            lifecycle.adopt_prepared(0.0)
            vram.stage = "warmup"
            lifecycle.warmup(
                lambda: result.update(warmup=warmup(41, output.artifacts / "warmup.mp4", vram)),
                includes_model_load=True,
            )
            _check_warmup_budget(result, name, warmup_budget_seconds)
            vram.stage = "measured"
            _run_samples(
                result,
                name,
                lifecycle,
                lambda index: measured(42 + index, output.artifacts / f"video-{index}.mp4", vram),
            )
        except Exception as error:
            result["status"], result["error"] = "failed", str(error)
        finally:
            vram.stage = "cleanup"
            result["total_seconds"] = time.perf_counter() - started
    (output.artifacts / "results.json").write_text(json.dumps(result, indent=2))
    return result


def arm(
    build: str,
    output: RunPaths,
    context: dict[str, Any],
    deadline: float,
    extra_args: tuple[str, ...] = (),
    fresh_prompts: bool = False,
    fast_adapter_sampling: bool = False,
    warmup_budget_seconds: float | None = None,
    record: tuple[str, str, str] | None = None,
) -> dict[str, Any]:
    directory, command, env = _launch_context(build, extra_args)
    warmup_body = request_body(PROMPT + " Warmup view: sunset." if fresh_prompts else PROMPT)

    def warmup() -> dict[str, Any]:
        return image_request(warmup_body, output.artifacts / "warmup.png", min(150, deadline - time.monotonic()))

    def measured(index: int) -> dict[str, Any]:
        body = request_body(PROMPT + f" View {index + 1}: gentle clouds." if fresh_prompts else PROMPT)
        row = image_request(body, output.artifacts / f"image-{index}.png", min(150, deadline - time.monotonic()))
        row["request"] = body
        return row

    return run_server_arm(
        build,
        output,
        context,
        deadline,
        command,
        directory,
        env,
        lambda process, limit: await_ready(process, limit),
        warmup,
        measured,
        extra={
            "release_asset": (directory / ".release_asset").read_text().strip(),
            "version": subprocess.check_output(
                [str(directory / project_cfg.exe_name("sd-cli")), "--version"], text=True, env=env
            ).strip(),
        },
        request=warmup_body,
        fast_adapter_sampling=fast_adapter_sampling,
        warmup_budget_seconds=warmup_budget_seconds,
        record_target=record,
    )


def preflight() -> dict[str, Any]:
    context = dict(require_native_execution("sd.cpp backend comparison"))
    if launch_util.llama_server_running() or any(listening(p) for p in (1234, 1235, PORT)):
        raise RuntimeError("Existing backend detected; no process stopped")
    names = {
        project_cfg.exe_name(name)
        for name in (
            "sd-cli",
            "sd-server",
            "strata",
            "audiocpp_server",
            "koboldcpp",
            "koboldcpp-nocuda",
            "koboldcpp-launcher",
        )
    }
    if any((p.info["name"] or "").lower() in names for p in psutil.process_iter(["name"])):
        raise RuntimeError("Existing native model process detected; no process stopped")
    return context


def run_named_arms(
    output: RunPaths,
    title: str,
    kind: str,
    settings: dict[str, Any],
    arms: list[tuple[str, ArmRunner]],
    resume: bool = False,
) -> None:
    """Run each named arm in order, stopping at the first failure. Resume keeps completed arms."""
    with report_run(output, title, kind, settings=settings) as report:
        for name, run in arms:
            folder = RunPaths(output.root / name)
            saved = folder.artifacts / "results.json"
            if resume and saved.is_file():
                loaded = json.loads(saved.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("Expected a JSON object")
                if loaded.get("status") == "completed":
                    print(f"[REUSE] {name}: completed result kept from {saved}", flush=True)
                    report.results.append(loaded)
                    report.save(output)
                    continue
            folder.create()
            result = run(folder)
            report.results.append(result)
            report.save(output)
            if result["status"] != "completed":
                report.status = "failed"
                raise RuntimeError(f"{name} failed; inspect saved logs before continuing")
    print(f"[RESULTS] {output.artifacts}", flush=True)


def main():
    context = preflight()
    output = BenchmarkPaths(__file__).new_run()
    print(f"[OUTPUT] {output.root}", flush=True)
    deadline = time.monotonic() + 480
    run_named_arms(
        output,
        "sdcpp/sdcpp_backend_compare",
        "image",
        {
            "execution_context": context,
            "seed": 42,
            "rng": "cpu",
            "threads": 8,
            "repetitions": 2,
            "controls": "same model, native server args, prompt, seed, sampler, steps, dimensions; full-workload warmup",
            "limits": "single ROCm-then-Vulkan order; OS caches not reset; sampled RAM/VRAM; no broad image-quality "
            "claim",
        },
        [
            (
                build,
                lambda folder, build=build: arm(
                    build, folder, context, deadline, record=(default_model_id(), "sdcpp", build)
                ),
            )
            for build in ("rocm", "vulkan")
        ],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    consent.flag(parser)
    parser.parse_args()
    consent.require(BENCHMARK_SECONDS)
    main()
