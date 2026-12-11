"""Matched LTX-2.5 image-to-video comparison across ComfyUI, sd.cpp Vulkan and sd.cpp ROCm, with VRAM evidence."""

import argparse
import json
import os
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
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.vram import BenchmarkVram
from scripts.config import project_config as project_cfg
from scripts.config.comfyui.workflow_overrides import LTXWorkflowOverrides, patch_image, workflow
from scripts.config.models import api as models
from scripts.launchers import launch_util
from scripts.launchers.asr.shared import comfyui_generation
from scripts.launchers.sdcpp import server as sdcpp_server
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
FIRST_FRAME_SOURCE = project_cfg.COMFYUI_ROCM_DIR / "output" / "sdxl_smoke_00001_.png"


def first_frame(target: Path) -> Path:
    """The shared first frame: the verified smoke image resized and cropped to the benchmark dimensions."""
    with Image.open(FIRST_FRAME_SOURCE) as picture:
        resized = picture.convert("RGB")
        scale = max(WIDTH / resized.width, HEIGHT / resized.height)
        resized = resized.resize((round(resized.width * scale), round(resized.height * scale)))
        left = (resized.width - WIDTH) // 2
        top = (resized.height - HEIGHT) // 2
        resized.crop((left, top, left + WIDTH, top + HEIGHT)).save(target)
    return target


def comfy_i2v_graph(prompt: str, seed: int) -> dict[str, Any]:
    """The saved LTX workflow as image-to-video with the benchmark first frame patched in."""
    saved = json.loads(comfyui_generation.DEFAULT_WORKFLOW.read_text(encoding="utf-8"))
    patch_image(saved, INPUT_NAME)
    # the saved mode decodes all 121 frames in one temporal tile, which spikes RAM past the guard
    overrides = LTXWorkflowOverrides(
        prompt=prompt, seconds=5, fps=FPS, resolution=480, temporal_tile=16, temporal_overlap=4
    )
    graph = workflow(saved, overrides)
    noise = next(node for node in graph.values() if node["class_type"] == "RandomNoise")
    noise["inputs"]["noise_seed"] = seed
    return graph


def sdcli_command(build: str, seed: int, output: Path, frame: Path) -> tuple[Path, list[str], dict[str, str]]:
    """One vid_gen command for a build, with catalog LTX assets and the shared first frame."""
    directory = sdcpp_server.build_dir(build)
    command = [
        str(directory / project_cfg.exe_name("sd-cli")),
        "-M",
        "vid_gen",
        # flash attention matches the server launches
        # without it ROCm sampling runs about 6x slower
        "--attn-type",
        "off,diffusion=flash",
        "--diffusion-model",
        str(models.path("comfyui/ltx-2.5-22b-distilled-UD-Q3_K_XL")),
        "--clip_g",
        str(models.path("comfyui/gemma4-12b-with-proj-ltx-2.5-Q4_K_M")),
        "--vae",
        str(models.path("comfyui/ltx-2.5-video-vae-conv-bf16-unsloth")),
        "--audio-vae",
        str(models.path("comfyui/ltx-2.5-audio-vae-bf16-unsloth")),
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
        # sd.cpp spells the ancestral sampler euler_a while ComfyUI calls it euler_ancestral
        "euler_a",
        "-s",
        str(seed),
        "-o",
        str(output),
    ]
    env = os.environ.copy()
    paths = [str(directory)]
    if build == "rocm":
        paths.append(str(project_cfg.ROCM_SDK_BIN_DIR))
    env["PATH"] = os.pathsep.join([*paths, env.get("PATH", "")])
    env.pop("PYTHONHOME", None)
    return directory, command, env


def cli_arm(build: str, output: RunPaths, context: dict[str, Any], deadline: float, frame: Path) -> dict[str, Any]:
    """One sd.cpp build through sd-cli vid_gen: a fresh process per repetition, load included."""

    def run_once(seed: int, path: Path, vram: BenchmarkVram) -> dict[str, Any]:
        directory, command, env = sdcli_command(build, seed, path, frame)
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

    # ROCm sampling measured about 55 s per step at this size, so its probe budget is honestly larger
    budget = 600.0 if build == "rocm" else 300.0
    return backend_compare.run_cli_arm(build, output, context, run_once, run_once, warmup_budget_seconds=budget)


def comfy_request(prompt: str, seed: int) -> dict[str, Any]:
    return {"prompt": prompt, "seed": seed, "image": INPUT_NAME}


def comfy_video_request(prompt: str, seed: int, path: Path) -> dict[str, Any]:
    start = time.perf_counter()
    base = f"http://127.0.0.1:{COMFY_PORT}"
    prompt_id = comfyui_generation._submit(base, comfy_i2v_graph(prompt, seed))
    entry = comfyui_generation._wait(base, prompt_id)
    item = comfyui_generation._output_file(entry, "videos")
    path.write_bytes(comfyui_generation._fetch(base, item))
    return {"seconds": time.perf_counter() - start, "video": str(path), "seed": seed}


def comfy_arm(output: RunPaths, context: dict[str, Any], deadline: float, frame: Path) -> dict[str, Any]:
    """The ComfyUI arm through the shared server runner, same prompt and first frame as the CLI arms."""
    shutil.copyfile(frame, project_cfg.COMFYUI_ROCM_DIR / "input" / INPUT_NAME)

    def warmup() -> dict[str, Any]:
        return comfy_video_request(PROMPT, 41, output.artifacts / "warmup.mp4")

    def measured(index: int) -> dict[str, Any]:
        # one constant prompt: the LTX conditioning cache then hits after warmup instead of
        # reloading the text encoder between repetitions
        row = comfy_video_request(PROMPT, 42 + index, output.artifacts / f"video-{index}.mp4")
        row["request"] = comfy_request(PROMPT, 42 + index)
        return row

    return image_backend_compare.comfy_server_arm(
        output, context, deadline, warmup, measured, comfy_request(PROMPT, 42), warmup_budget_seconds=300.0
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--arm", action="append", choices=["comfyui", "vulkan", "rocm"], help="run only this arm (repeatable)"
    )
    parser.add_argument("--resume", help="reuse completed arms from this existing run folder")
    consent.flag(parser)
    args = parser.parse_args(argv)
    print(
        f"[PLAN] selected arms x (warmup + 2 measured) image-to-video at {WIDTH}x{HEIGHT}, {FRAMES} frames, "
        f"{STEPS} steps: all three together estimate roughly 15 to 25 minutes total",
        flush=True,
    )
    consent.require(BENCHMARK_SECONDS)
    context = backend_compare.preflight()
    if listening(COMFY_PORT):
        raise RuntimeError("Existing ComfyUI detected on the comparison port; no process stopped")
    output = RunPaths(Path(args.resume).resolve()) if args.resume else BenchmarkPaths(__file__).new_run()
    if args.resume:
        output.create()
    print(f"[OUTPUT] {output.root}", flush=True)
    frame = first_frame(output.artifacts / "first_frame.png")
    deadline = time.monotonic() + 2400
    arms = [
        ("vulkan", lambda folder: cli_arm("vulkan", folder, context, deadline, frame)),
        ("rocm", lambda folder: cli_arm("rocm", folder, context, deadline, frame)),
        ("comfyui", lambda folder: comfy_arm(folder, context, deadline, frame)),
    ]
    selected = [(name, run) for name, run in arms if not args.arm or name in args.arm]
    backend_compare.run_named_arms(
        output,
        "sdcpp/video_backend_compare",
        "video",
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
