"""Measure MiniMax H3 Pika LoRA video generation with timing and sampled VRAM."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import aiohttp

from scripts.benchmarks.media_inputs.comfyui import video_runner
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import report_run
from scripts.config import project_config as project_cfg
from scripts.config.comfyui import minimax_h3, video_overlay
from scripts.launchers.runtime import gpu_memory
from scripts.shared import consent
from scripts.shared.platform import terminal

PORT = 8190
TIMEOUT_SECONDS = 1200
PROMPT_FALLBACK = "a girl turns around"
IMAGE_FALLBACK = "1.jpg"
WIDTH = minimax_h3.DEFAULT_WIDTH
HEIGHT = minimax_h3.DEFAULT_HEIGHT
LENGTH = minimax_h3.DEFAULT_LENGTH
SEED = minimax_h3.DEFAULT_SEED
FLEX_SIGMAS = minimax_h3.FLEX_SIGMAS
CASES = minimax_h3.CASES
UNET = minimax_h3.UNET
ENCODER = minimax_h3.ENCODER
VIDEO_VAE = minimax_h3.VIDEO_VAE
AUDIO_VAE = minimax_h3.AUDIO_VAE
LORAS = minimax_h3.LORAS


def _build_graph(case: str, *, image: str, prompt: str, prefix: str) -> dict[str, Any]:
    """Return the MiniMax H3 FL2VA API graph for one Pika adapter."""
    return minimax_h3.build_graph(case, image=image, prompt=prompt, prefix=prefix)


def _settings() -> tuple[str, str]:
    image = video_overlay.image() or IMAGE_FALLBACK
    prompt = video_overlay.prompt() or PROMPT_FALLBACK
    return image, prompt


def _require_files(model_root: Path, case: str) -> None:
    required = (
        model_root / "unet" / UNET,
        model_root / "text_encoders" / ENCODER,
        model_root / "vae" / VIDEO_VAE,
        model_root / "vae" / AUDIO_VAE,
        model_root / "lora" / LORAS[case],
    )
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("Missing MiniMax H3 assets: " + ", ".join(missing))


def _stage_image(comfy: Path, paths: RunPaths, image: str) -> None:
    source = comfy / "input" / image
    if not source.is_file():
        raise FileNotFoundError(source)
    target = paths.temp / image
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())


def _server_command(python: Path, paths: RunPaths, flags: list[str], port: int) -> list[str]:
    return [
        str(python),
        "main.py",
        *flags,
        "--listen",
        "127.0.0.1",
        "--port",
        str(port),
        "--disable-auto-launch",
        "--input-directory",
        str(paths.temp),
        "--output-directory",
        str(paths.artifacts / "videogen"),
        "--temp-directory",
        str(paths.temp / "comfy"),
    ]


async def _run_case(
    args: argparse.Namespace, paths: RunPaths, results: list[dict[str, Any]], case: str, image: str, prompt: str
) -> None:
    comfy = project_cfg.COMFYUI_ROCM_DIR
    python = comfy / "python_env" / project_cfg.exe_name("python")
    model_root = project_cfg.DATA_DIR / "videogen"
    _require_files(model_root, case)
    _stage_image(comfy, paths, image)
    label = f"minimax-{case}"
    graph = _build_graph(case, image=image, prompt=prompt, prefix=f"video/{label}")
    (paths.artifacts / f"{label}-prompt.json").write_text(json.dumps(graph, indent=2), encoding="utf-8")
    flags, overrides = video_runner.launch_options()
    command = _server_command(python, paths, flags, args.port)
    env = video_runner.server_env(python, comfy, overrides)
    base = f"http://127.0.0.1:{args.port}"
    video_runner.check_ports(args.port)
    startup = time.monotonic()
    with (paths.logs / f"{label}-server.log").open("wb") as server_log:
        video_runner.rocm_sdk_env(comfy, python, env, server_log)
        process = video_runner.launch_process(comfy, command, env, server_log)
        try:
            info = video_runner.wait_object_info(base, process)
            startup_seconds = time.monotonic() - startup
            missing = {node["class_type"] for node in graph.values()} - info.keys()
            if missing:
                raise RuntimeError(f"Missing ComfyUI nodes: {sorted(missing)}")
            metadata = {
                "case": case,
                "lora": LORAS[case],
                "model": UNET,
                "encoder": ENCODER,
                "image": image,
                "prompt": prompt,
                "width": WIDTH,
                "height": HEIGHT,
                "length": LENGTH,
                "seed": SEED,
                "command": command,
                "environment": overrides,
            }

            async def run_clip(clip_label: str, monitor: gpu_memory.GpuMemoryMonitor) -> dict[str, Any]:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
                    return await video_runner.generate_workflow(
                        session,
                        base,
                        graph,
                        paths,
                        clip_label,
                        TIMEOUT_SECONDS,
                        monitor,
                        progress_total=4,
                        progress_node="13",
                        sampler_node="13",
                        decode_node_ids=("14", "15"),
                    )

            def report_clip(clip_label: str, result: dict[str, Any], memory_note: str) -> None:
                print(
                    f"[RESULT] {clip_label}: {result['seconds']:.2f}s; "
                    f"sampler {result['sampler_seconds']:.2f}s; {memory_note}",
                    flush=True,
                )

            await video_runner.run_repeats(
                args, paths, results, metadata, process, startup_seconds, label, run_clip, report_clip
            )
        finally:
            video_runner.stop_process(process)
            video_runner.check_ports(args.port)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=(*CASES, "all"), default="turbo")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-vram-monitor", action="store_true", help="Disable sampled OS VRAM monitoring")
    parser.add_argument(
        "--terminal",
        action="store_true",
        help="Open a visible console window with the progress bar while this process waits",
    )
    return parser


async def _benchmark(args: argparse.Namespace, paths: RunPaths, results: list[dict[str, Any]]) -> None:
    image, prompt = _settings()
    cases = CASES if args.case == "all" else (args.case,)
    for case in cases:
        await _run_case(args, paths, results, case, image, prompt)


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    paths = BenchmarkPaths(__file__).new_run()
    with report_run(paths, "MiniMax H3 Pika video benchmark", "videogen", settings=vars(args)) as report:
        print(f"[OUTPUT] {paths.root}", flush=True)
        asyncio.run(_benchmark(args, paths, report.results))


if __name__ == "__main__":
    code = terminal.reexec_in_visible_console(
        "scripts.benchmarks.media_inputs.comfyui.minimax_h3_video", sys.argv[1:], "MiniMax H3 Pika video benchmark"
    )
    if code is not None:
        raise SystemExit(code)
    consent.require(BENCHMARK_SECONDS)
    main()
