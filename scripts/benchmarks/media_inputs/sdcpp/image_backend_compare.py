"""Same-settings image comparison across ComfyUI, sd.cpp ROCm and sd.cpp Vulkan, with VRAM evidence."""

import argparse
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.benchmarks.media_inputs.sdcpp import sdcpp_backend_compare as backend_compare
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import report_run
from scripts.config import project_config as project_cfg
from scripts.launchers import launcher_config as cfg
from scripts.launchers.asr.shared import comfyui_generation
from scripts.launchers.runtime.execution_context import require_native_execution
from scripts.shared import consent
from scripts.shared.backends import listening
from scripts.shared.wait import http_ready, wait_ready

COMFY_PORT = 18188
COMFY_DIR = project_cfg.COMFYUI_ROCM_DIR
COMFY_PYTHON = COMFY_DIR / "python_env" / "python.exe"
PROMPT = backend_compare.PROMPT


def comfy_request(prompt: str, seed: int) -> dict[str, Any]:
    """The shared defaults as a workspace image request, so all three arms sample identically."""
    defaults = cfg.SDCPP_REQUEST_DEFAULTS
    sampler = str(defaults["sampler_name"])
    return {
        "prompt": prompt,
        "negative": defaults["negative_prompt"],
        "width": defaults["width"],
        "height": defaults["height"],
        "steps": defaults["steps"],
        "cfg_scale": defaults["cfg_scale"],
        "seed": seed,
        # sd.cpp spells the ancestral sampler euler_a while ComfyUI calls it euler_ancestral
        "sampler_name": {"euler_a": "euler_ancestral"}.get(sampler, sampler),
    }


def comfy_image_request(prompt: str, seed: int, path: Path, timeout: float) -> dict[str, Any]:
    """One timed ComfyUI generation through the workspace graph helpers."""
    start = time.perf_counter()
    graph = comfyui_generation.image_graph(comfy_request(prompt, seed))
    prompt_id = comfyui_generation._submit(f"http://127.0.0.1:{COMFY_PORT}", graph)
    entry = comfyui_generation._wait(f"http://127.0.0.1:{COMFY_PORT}", prompt_id)
    item = comfyui_generation._output_file(entry, "images")
    raw = comfyui_generation._fetch(f"http://127.0.0.1:{COMFY_PORT}", item)
    path.write_bytes(raw)
    return {"seconds": time.perf_counter() - start, "image": str(path), "comfyui_file": item["filename"]}


def comfy_server_arm(
    output: RunPaths,
    context: dict[str, Any],
    deadline: float,
    warmup: Callable[[], dict[str, Any]],
    measured: Callable[[int], dict[str, Any]],
    request: dict[str, Any],
    warmup_budget_seconds: float | None = None,
) -> dict[str, Any]:
    """One resident ComfyUI server arm through the shared server runner."""
    command = [str(COMFY_PYTHON), "main.py", "--listen", "127.0.0.1", "--port", str(COMFY_PORT)]

    def ready(process: subprocess.Popen[bytes], limit: float) -> None:
        wait_ready(
            lambda: http_ready(f"http://127.0.0.1:{COMFY_PORT}/system_stats"),
            max(0.0, min(limit - time.monotonic(), 180)),
            label="comfyui",
            process=process,
            interval=1.0,
        )

    return backend_compare.run_server_arm(
        "comfyui",
        output,
        context,
        deadline,
        command,
        COMFY_DIR,
        os.environ.copy(),
        ready,
        warmup,
        measured,
        request=request,
        warmup_budget_seconds=warmup_budget_seconds,
    )


def comfy_arm(output: RunPaths, context: dict[str, Any], deadline: float) -> dict[str, Any]:
    """The ComfyUI image arm: same prompt, defaults and repetitions as the sd.cpp arms."""

    def warmup() -> dict[str, Any]:
        return comfy_image_request(PROMPT + " Warmup view: sunset.", 41, output.artifacts / "warmup.png", deadline)

    def measured(index: int) -> dict[str, Any]:
        body = comfy_request(PROMPT + f" View {index + 1}: gentle clouds.", 42 + index)
        row = comfy_image_request(body["prompt"], 42 + index, output.artifacts / f"image-{index}.png", deadline)
        row["request"] = body
        return row

    return comfy_server_arm(
        output, context, deadline, warmup, measured, comfy_request(PROMPT, 42), warmup_budget_seconds=120.0
    )


def main() -> None:
    context = backend_compare.preflight()
    if listening(COMFY_PORT):
        raise RuntimeError("Existing ComfyUI detected on the comparison port; no process stopped")
    require_native_execution("image backend comparison")
    output = BenchmarkPaths(__file__).new_run()
    print(f"[OUTPUT] {output.root}", flush=True)
    deadline = time.monotonic() + 1500
    with report_run(
        output,
        "sdcpp/image_backend_compare",
        "image",
        settings={
            "execution_context": context,
            "controls": "same Nova3D model, prompt, seed sequence, sampler, steps, cfg and dimensions "
            "(the sd.cpp request defaults) on every arm; full-workload warmup per arm",
            "repetitions": 2,
            "limits": "single arm order comfyui, rocm, vulkan; OS caches not reset; ComfyUI identical-request "
            "cache avoided by a fresh seed and prompt suffix per repetition; sampled RAM/VRAM with stage peaks "
            "and usage distributions; no broad image-quality claim",
            "env_passthrough": "comfyui arm inherits the shell environment via subprocess defaults",
        },
    ) as report:
        arms = (
            ("comfyui", lambda folder: comfy_arm(folder, context, deadline)),
            (
                "rocm",
                lambda folder: backend_compare.arm("rocm", folder, context, deadline, warmup_budget_seconds=120.0),
            ),
            (
                "vulkan",
                lambda folder: backend_compare.arm("vulkan", folder, context, deadline, warmup_budget_seconds=120.0),
            ),
        )
        for name, run in arms:
            folder = RunPaths(output.root / name)
            folder.create()
            result = run(folder)
            report.results.append(result)
            report.save(output)
            if result["status"] != "completed":
                report.status = "failed"
                raise RuntimeError(f"{name} failed; inspect saved logs before continuing")
    print(f"[RESULTS] {output.artifacts}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    consent.flag(parser)
    parser.parse_args()
    print(
        "[PLAN] 3 arms (comfyui, sd.cpp rocm, sd.cpp vulkan) x (startup + warmup + 2 measured) "
        "at the sd.cpp request defaults: estimate roughly 6 to 10 minutes total",
        flush=True,
    )
    consent.require(BENCHMARK_SECONDS)
    main()
