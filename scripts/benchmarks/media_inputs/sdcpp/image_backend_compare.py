"""Same-settings image comparison across ComfyUI, sd.cpp ROCm and sd.cpp Vulkan, with VRAM evidence."""

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.benchmarks.media_inputs.sdcpp import sdcpp_backend_compare as backend_compare
from scripts.benchmarks.shared.backends import listening
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import RunPaths
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.models.packages import package_for_member
from scripts.launchers.speech.asr.shared import comfyui_generation
from scripts.shared import consent
from scripts.shared.execution_context import require_native_execution
from scripts.shared.wait import http_ready, wait_ready

COMFY_PORT = 18188
COMFY_DIR = project_cfg.COMFYUI_ROCM_DIR
COMFY_PYTHON = COMFY_DIR / "python_env" / "python.exe"
PROMPT = backend_compare.PROMPT


def _nova_model_id() -> str:
    path = Path(base_cfg.SDCPP_MODELS[str(base_cfg.SDCPP_SERVICE.model)])
    label = model_cfg.label_for_path(path)
    if label:
        return package_for_member(label) or label
    return str(base_cfg.SDCPP_SERVICE.model)


def _comfy_request(prompt: str, seed: int) -> dict[str, Any]:
    """The shared defaults as a workspace image request, so all three arms sample identically.

    sd.cpp spells the ancestral sampler euler_a while
    ComfyUI calls it euler_ancestral
    """
    defaults = speech_cfg.SDCPP_REQUEST_DEFAULTS
    sampler = str(defaults["sampler_name"])
    return {
        "prompt": prompt,
        "negative": defaults.get("negative_prompt", ""),
        "width": defaults["width"],
        "height": defaults["height"],
        "steps": defaults["steps"],
        "cfg_scale": defaults["cfg_scale"],
        "seed": seed,
        "sampler_name": {"euler_a": "euler_ancestral"}.get(sampler, sampler),
    }


def _comfy_image_request(prompt: str, seed: int, path: Path, timeout: float) -> dict[str, Any]:
    """One timed ComfyUI generation through the workspace graph helpers."""
    start = time.perf_counter()
    graph = comfyui_generation.image_graph(_comfy_request(prompt, seed))
    prompt_id = comfyui_generation.submit(f"http://127.0.0.1:{COMFY_PORT}", graph)
    entry = comfyui_generation.wait(f"http://127.0.0.1:{COMFY_PORT}", prompt_id)
    item = comfyui_generation.output_file(entry, "images")
    raw = comfyui_generation.fetch(f"http://127.0.0.1:{COMFY_PORT}", item)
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
    record: tuple[str, str, str] | None = None,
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
        record_target=record,
    )


def _comfy_arm(output: RunPaths, context: dict[str, Any], deadline: float) -> dict[str, Any]:
    """The ComfyUI image arm: same prompt, defaults and repetitions as the sd.cpp arms."""

    def warmup() -> dict[str, Any]:
        return _comfy_image_request(PROMPT + " Warmup view: sunset.", 41, output.artifacts / "warmup.png", deadline)

    def measured(index: int) -> dict[str, Any]:
        body = _comfy_request(PROMPT + f" View {index + 1}: gentle clouds.", 42 + index)
        row = _comfy_image_request(body["prompt"], 42 + index, output.artifacts / f"image-{index}.png", deadline)
        row["request"] = body
        return row

    return comfy_server_arm(
        output,
        context,
        deadline,
        warmup,
        measured,
        _comfy_request(PROMPT, 42),
        warmup_budget_seconds=120.0,
        record=(_nova_model_id(), "comfyui", "rocm"),
    )


def main(argv: list[str] | None = None) -> None:
    args = backend_compare.comparison_arguments(__doc__, ["comfyui", "rocm", "vulkan"], argv)
    print("[PLAN] arms x (startup + warmup + 2 measured): ~6-10 min total", flush=True)
    consent.require(BENCHMARK_SECONDS)
    context = backend_compare.preflight()
    if listening(COMFY_PORT):
        raise RuntimeError("Existing ComfyUI detected on the comparison port; no process stopped")
    require_native_execution("image backend comparison")
    output = backend_compare.comparison_output(args, __file__)
    deadline = time.monotonic() + 1500
    arms = [
        ("comfyui", lambda folder: _comfy_arm(folder, context, deadline)),
        (
            "rocm",
            lambda folder: backend_compare.arm(
                "rocm",
                folder,
                context,
                deadline,
                warmup_budget_seconds=120.0,
                record=(_nova_model_id(), "sdcpp", "rocm"),
            ),
        ),
        (
            "vulkan",
            lambda folder: backend_compare.arm(
                "vulkan",
                folder,
                context,
                deadline,
                warmup_budget_seconds=120.0,
                record=(_nova_model_id(), "sdcpp", "vulkan"),
            ),
        ),
    ]
    selected = [(name, run) for name, run in arms if not args.arm or name in args.arm]
    backend_compare.run_named_arms(
        output,
        "sdcpp/image_backend_compare",
        "image",
        {
            "execution_context": context,
            "controls": "same Nova3D model, prompt, seed sequence, sampler, steps, cfg and dimensions "
            "(the sd.cpp request defaults) on every arm; full-workload warmup per arm",
            "repetitions": 2,
            "limits": "single arm order comfyui, rocm, vulkan; OS caches not reset; ComfyUI identical-request "
            "cache avoided by a fresh seed and prompt suffix per repetition; sampled RAM/VRAM with stage peaks "
            "and usage distributions; no broad image-quality claim",
            "env_passthrough": "comfyui arm inherits the shell environment via subprocess defaults",
        },
        selected,
        resume=bool(args.resume),
    )


if __name__ == "__main__":
    main()
