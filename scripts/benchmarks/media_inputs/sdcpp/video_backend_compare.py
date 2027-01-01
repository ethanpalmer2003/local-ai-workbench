"""Matched LTX-2.5 image-to-video comparison across ComfyUI, sd.cpp Vulkan and sd.cpp ROCm, with VRAM evidence."""

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from PIL import Image

from scripts.benchmarks.media_inputs.sdcpp import image_backend_compare
from scripts.benchmarks.media_inputs.sdcpp import sdcpp_backend_compare as backend_compare
from scripts.benchmarks.shared.backends import listening
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import RunPaths
from scripts.benchmarks.shared.resources import BenchmarkResources
from scripts.config import project_config as project_cfg
from scripts.config.comfyui.workflow_overrides import LTXWorkflowOverrides, patch_image, workflow
from scripts.config.models import api as models
from scripts.launchers import launch_util
from scripts.launchers.sdcpp import server as sdcpp_server
from scripts.launchers.speech.asr.shared import comfyui_generation
from scripts.shared import consent

COMFY_PORT = 18188
PROMPT = "a small red cube on a table, studio light"
WIDTH = 640
HEIGHT = 352
FRAMES = 121
FPS = 24
STEPS = 8
STRENGTH = 0.7
INPUT_NAME = "benchmark_first_frame.png"
FIRST_FRAME_SOURCE = project_cfg.COMFYUI_OUTPUT_DIR / "sdxl_smoke_00001_.png"


def _first_frame(target: Path) -> Path:
    """The shared first frame: the verified smoke image resized and cropped to the benchmark dimensions."""
    with Image.open(FIRST_FRAME_SOURCE) as picture:
        resized = picture.convert("RGB")
        scale = max(WIDTH / resized.width, HEIGHT / resized.height)
        resized = resized.resize((round(resized.width * scale), round(resized.height * scale)))
        left = (resized.width - WIDTH) // 2
        top = (resized.height - HEIGHT) // 2
        resized.crop((left, top, left + WIDTH, top + HEIGHT)).save(target)
    return target


def _comfy_i2v_graph(prompt: str, seed: int) -> dict[str, Any]:
    """The saved LTX workflow as image-to-video with the benchmark first frame patched in.

    the saved mode decodes all 121 frames in one temporal
    tile, which spikes RAM past the guard
    """
    saved = json.loads(comfyui_generation.DEFAULT_WORKFLOW.read_text(encoding="utf-8"))
    patch_image(saved, INPUT_NAME)
    overrides = LTXWorkflowOverrides(
        prompt=prompt, seconds=5, fps=FPS, resolution=480, temporal_tile=16, temporal_overlap=4
    )
    graph = workflow(saved, overrides)
    noise = next(node for node in graph.values() if node["class_type"] == "RandomNoise")
    noise["inputs"]["noise_seed"] = seed
    return graph


def _sdcli_command(build: str, seed: int, output: Path, frame: Path) -> tuple[Path, list[str], dict[str, str]]:
    """One vid_gen command for a build, with catalog LTX assets and the shared first frame.

    flash attention matches the server launches
    without it ROCm sampling runs about 6x slower
    sd.cpp spells the ancestral sampler euler_a while ComfyUI calls it euler_ancestral
    """
    directory = sdcpp_server.build_dir(build)
    command = [
        str(directory / project_cfg.exe_name("sd-cli")),
        "-M",
        "vid_gen",
        "--attn-type",
        "off,diffusion=flash",
        "--diffusion-model",
        str(models.path("videogen/unet/ltx-2.5-22b-distilled-UD-Q4_K_XL.gguf")),
        "--clip_g",
        str(models.path("videogen/clip/gemma4-12b-with-proj-ltx-2.5-Q5_K_M.gguf")),
        "--vae",
        str(models.path("videogen/vae/ltx-2.5-video-vae-conv-bf16-unsloth.safetensors")),
        "--audio-vae",
        str(models.path("videogen/vae/ltx-2.5-audio-vae-bf16-unsloth.safetensors")),
        "--init-img",
        str(frame),
        "--strength",
        str(STRENGTH),
        "-p",
        PROMPT,
        "-W",
        str(WIDTH),
        "-H",
        str(HEIGHT),
        "--video-frames",
        str(FRAMES),
        "--fps",
        str(FPS),
        "--steps",
        str(STEPS),
        "--cfg-scale",
        "1.0",
        "--sampling-method",
        "euler_a",
        "-s",
        str(seed),
        "-o",
        str(output),
    ]
    return directory, command, backend_compare.subprocess_environment(build, directory)


def _cli_arm(build: str, output: RunPaths, context: dict[str, Any], deadline: float, frame: Path) -> dict[str, Any]:
    """One sd.cpp build through sd-cli vid_gen: a fresh process per repetition, load included.

    ROCm sampling measured about 55 s per step at this size,
    so its probe budget is honestly larger
    """

    def run_once(seed: int, path: Path, vram: BenchmarkResources) -> dict[str, Any]:
        directory, command, env = _sdcli_command(build, seed, path, frame)
        start = time.perf_counter()
        with (output.logs / f"{build}-{seed}.log").open("wb") as log:
            process = subprocess.Popen(command, cwd=directory, env=env, stdout=log, stderr=subprocess.STDOUT)
            vram.watch_backend(f"sdcpp-{build}", [process.pid])
            try:
                code = process.wait(timeout=max(1.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired as error:
                launch_util.kill_process_tree(process.pid)
                raise RuntimeError(f"sd-cli {build} exceeded its deadline and was killed") from error
        if code != 0 or not path.is_file():
            raise RuntimeError(f"sd-cli {build} exited {code}; see logs/{build}-{seed}.log")
        return {
            "seconds": time.perf_counter() - start,
            "output": str(path),
            "bytes": path.stat().st_size,
            "seed": seed,
            "command": command,
        }

    budget = 600.0 if build == "rocm" else 300.0
    return backend_compare.run_cli_arm(build, output, context, run_once, run_once, warmup_budget_seconds=budget)


def _comfy_request(prompt: str, seed: int) -> dict[str, Any]:
    return {"prompt": prompt, "seed": seed, "image": INPUT_NAME}


def _comfy_video_request(prompt: str, seed: int, path: Path) -> dict[str, Any]:
    start = time.perf_counter()
    base = f"http://127.0.0.1:{COMFY_PORT}"
    prompt_id = comfyui_generation.submit(base, _comfy_i2v_graph(prompt, seed))
    entry = comfyui_generation.wait(base, prompt_id)
    item = comfyui_generation.output_file(entry, "videogen")
    path.write_bytes(comfyui_generation.fetch(base, item))
    return {"seconds": time.perf_counter() - start, "videogen": str(path), "seed": seed}


def _comfy_arm(output: RunPaths, context: dict[str, Any], deadline: float, frame: Path) -> dict[str, Any]:
    """The ComfyUI arm through the shared server runner, same prompt and first frame as the CLI arms."""
    shutil.copyfile(frame, project_cfg.COMFYUI_ROCM_DIR / "input" / INPUT_NAME)

    def warmup() -> dict[str, Any]:
        return _comfy_video_request(PROMPT, 41, output.artifacts / "warmup.mp4")

    def measured(index: int) -> dict[str, Any]:
        """one constant prompt: the LTX conditioning cache then hits after warmup instead of.

        reloading the text encoder
        between repetitions.
        """
        row = _comfy_video_request(PROMPT, 42 + index, output.artifacts / f"video-{index}.mp4")
        row["request"] = _comfy_request(PROMPT, 42 + index)
        return row

    return image_backend_compare.comfy_server_arm(
        output, context, deadline, warmup, measured, _comfy_request(PROMPT, 42), warmup_budget_seconds=300.0
    )


def main(argv: list[str] | None = None) -> None:
    args = backend_compare.comparison_arguments(__doc__, ["comfyui", "vulkan", "rocm"], argv)
    print(f"[PLAN] arms x (warmup + 2 measured) {WIDTH}x{HEIGHT} {FRAMES}f {STEPS}s: ~15-25 min total", flush=True)
    consent.require(BENCHMARK_SECONDS)
    context = backend_compare.preflight()
    if listening(COMFY_PORT):
        raise RuntimeError("Existing ComfyUI detected on the comparison port; no process stopped")
    output = backend_compare.comparison_output(args, __file__)
    frame = _first_frame(output.artifacts / "first_frame.png")
    deadline = time.monotonic() + 2400
    arms = [
        ("vulkan", lambda folder: _cli_arm("vulkan", folder, context, deadline, frame)),
        ("rocm", lambda folder: _cli_arm("rocm", folder, context, deadline, frame)),
        ("comfyui", lambda folder: _comfy_arm(folder, context, deadline, frame)),
    ]
    selected = [(name, run) for name, run in arms if not args.arm or name in args.arm]
    backend_compare.run_named_arms(
        output,
        "sdcpp/video_backend_compare",
        "videogen",
        {
            "execution_context": context,
            "controls": f"same LTX-2.5 distilled GGUF, Gemma conditioner, shared first frame, prompt, "
            f"{WIDTH}x{HEIGHT}, {FRAMES} frames at {FPS} fps, {STEPS} steps, euler ancestral, strength "
            f"{STRENGTH} and seed sequence 41-43 per arm; ComfyUI saved i2v workflow, sd.cpp by sd-cli vid_gen",
            "repetitions": 2,
            "limits": "single arm order vulkan, rocm, comfyui; OS caches not reset; sd.cpp CLI arms reload "
            "models every repetition while the ComfyUI arm stays resident with a 16-frame temporal decode tile "
            "and one constant prompt so its conditioning cache hits after warmup; sampled RAM/VRAM with stage "
            "peaks and usage distributions; no motion-quality claim",
        },
        selected,
        resume=bool(args.resume),
    )


if __name__ == "__main__":
    main()
