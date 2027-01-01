"""Measure ComfyUI launcher settings and the local LTX 2.5 model with the saved I2V workflow.

one wrapper carries the launch settings. Its `set
"NAME=value"` lines decide the flags
"""

import argparse
import asyncio
import itertools
import json
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, NamedTuple

import aiohttp
from tqdm import tqdm

from scripts.benchmarks.media_inputs.comfyui.video_records import LaunchPlan
from scripts.benchmarks.media_inputs.comfyui.video_runner import (
    check_ports,
    generate_workflow,
    launch_options,
    launch_process,
    rocm_sdk_env,
    run_repeats,
    server_env,
    stop_process,
    wait_object_info,
)
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import report_run
from scripts.config import project_config as project_cfg
from scripts.config.comfyui import video_overlay
from scripts.config.comfyui.workflow_overrides import CONTROL_NAMES, LTXWorkflowOverrides, VAEDecode, VideoVAE, workflow
from scripts.config.models import api as model_cfg
from scripts.launchers.runtime import gpu_memory
from scripts.shared import consent
from scripts.shared.platform import terminal


class ModelGroup(NamedTuple):
    """One ComfyUI model folder and the file names expected in it."""

    folder: str
    files: tuple[str, ...]


MODEL = model_cfg.path("videogen/unet/ltx-2.5-22b-distilled-UD-Q4_K_XL.gguf").name
ENCODER = model_cfg.path("videogen/clip/gemma4-12b-with-proj-ltx-2.5-Q5_K_M.gguf").name
LAUNCH_CASES = ("baseline", "smart-on", "autotune-off", "triton-on", "dynamic-off", "pinned-on")
VALIDATION_CASES = ("all-on-1111", "smart-memory-off-0111", "all-off-0000")
TILE_STUDIES = {"tiles": "all", "tiles-spatial": "spatial", "tiles-temporal": "temporal"}
STUDIES = ("default", "validation", *TILE_STUDIES, *LAUNCH_CASES)
DEFAULT_WORKFLOW = project_cfg.FRAMEWORKS_DIR / "comfyui/rocm/user/default/workflows/video_ltx2_5_i2v_default.json"
BENCHMARK_PORT = 8190
CLIP_TIMEOUT_SECONDS = 900


def _tile_cases(group: str) -> tuple[tuple[str, LTXWorkflowOverrides], ...]:
    cases = []
    if group in {"all", "spatial"}:
        for resolution in (480, 640):
            for spatial, overlap in ((512, 64), (768, 192), (1024, 256)):
                cases.append(
                    (
                        f"spatial-r{resolution}-s{spatial}-o{overlap}",
                        LTXWorkflowOverrides(
                            seconds=5,
                            fps=24,
                            resolution=resolution,
                            mode=2,
                            spatial_tile=spatial,
                            spatial_overlap=overlap,
                            temporal_tile=128,
                            temporal_overlap=32,
                            video_vae=VideoVAE.DIFFUSION,
                            vae_decode=VAEDecode.TILED,
                        ),
                    )
                )
    if group in {"all", "temporal"}:
        for temporal, overlap in ((64, 16), (128, 32), (192, 48)):
            cases.append(
                (
                    f"temporal-t{temporal}-o{overlap}",
                    LTXWorkflowOverrides(
                        seconds=10,
                        fps=24,
                        resolution=480,
                        mode=2,
                        spatial_tile=512,
                        spatial_overlap=64,
                        temporal_tile=temporal,
                        temporal_overlap=overlap,
                        video_vae=VideoVAE.DIFFUSION,
                        vae_decode=VAEDecode.TILED,
                    ),
                )
            )
    return tuple(cases)


def _validation_options(case: str) -> tuple[list[str], dict[str, str]]:
    flags, env = launch_options()
    controlled = {
        "--disable-triton-backend",
        "--enable-triton-backend",
        "--enable-dynamic-vram",
        "--disable-dynamic-vram",
        "--disable-smart-memory",
        "--use-sage-attention",
        "--use-flash-attention",
        "--use-pytorch-cross-attention",
        "--cache-none",
        "--cache-ram",
    }
    flags = [flag for flag in flags if flag not in controlled]
    flags.extend(("--use-sage-attention", "--cache-none"))
    if case == "all-off-0000":
        flags.extend(("--disable-smart-memory", "--enable-triton-backend", "--disable-dynamic-vram"))
        env["FLASH_ATTENTION_TRITON_AMD_AUTOTUNE"] = "FALSE"
    elif case in {"all-on-1111", "smart-memory-off-0111"}:
        flags.extend(("--disable-triton-backend", "--enable-dynamic-vram"))
        env["FLASH_ATTENTION_TRITON_AMD_AUTOTUNE"] = "TRUE"
        if case == "smart-memory-off-0111":
            flags.append("--disable-smart-memory")
    else:
        raise ValueError(f"Unknown validation case: {case}")
    return flags, env


def _isolated_launch_options(case: str) -> tuple[list[str], dict[str, str]]:
    """the wrapper disables pinned memory unconditionally. This case is the only way to compare it."""
    flags, env = _validation_options("smart-memory-off-0111")
    if case == "smart-on":
        flags.remove("--disable-smart-memory")
    elif case == "autotune-off":
        env["FLASH_ATTENTION_TRITON_AMD_AUTOTUNE"] = "FALSE"
    elif case == "triton-on":
        flags[flags.index("--disable-triton-backend")] = "--enable-triton-backend"
    elif case == "dynamic-off":
        flags[flags.index("--enable-dynamic-vram")] = "--disable-dynamic-vram"
    elif case == "pinned-on":
        if "--disable-pinned-memory" in flags:
            flags.remove("--disable-pinned-memory")
    elif case != "baseline":
        raise ValueError(f"Unknown launch case: {case}")
    return flags, env


def _workflow_vaes(saved: dict[str, Any], selected_vae: str | None) -> tuple[str, ...]:
    vaes = tuple(
        node["widgets_values_named"]["vae_name"]
        for node in saved["nodes"]
        if node["type"] == "VAELoader" and node.get("mode", 0) == 0 and (node["id"] != 4 or selected_vae is None)
    )
    if selected_vae is not None:
        vaes += (selected_vae,)
    return vaes


def _require_model_files(model_root: Path, groups: Iterable[ModelGroup]) -> None:
    for folder, names in groups:
        for filename in names:
            if not (model_root / folder / filename).is_file():
                raise FileNotFoundError(model_root / folder / filename)


def _stage_source(saved: dict[str, Any], comfy: Path, paths: RunPaths) -> None:
    (paths.artifacts / "source-selected.json").write_text(json.dumps(saved, indent=2), encoding="utf-8")
    for node in saved["nodes"]:
        if node["type"] == "LoadImage" and node.get("mode", 0) == 0:
            image_name = node["widgets_values_named"]["image"]
            source_image = comfy / "input" / image_name
            if not source_image.is_file():
                overlay_image = video_overlay.image()
                if overlay_image:
                    source_image = comfy / "input" / overlay_image
            target_image = paths.temp / image_name
            target_image.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_image, target_image)


def _vae_settings(mode: str) -> tuple[VideoVAE, VAEDecode]:
    """Saved graph defaults, diffusion video VAE with tiled decode, or saved VAE with untiled decode."""
    if mode == "diffusion":
        return VideoVAE.DIFFUSION, VAEDecode.TILED
    if mode == "untiled":
        return VideoVAE.SAVED, VAEDecode.UNTILED
    return VideoVAE.SAVED, VAEDecode.SAVED


def _select_sources(args: argparse.Namespace, comfy: Path, model_root: Path, paths: RunPaths) -> dict[str, Any]:
    selected_vae = LTXWorkflowOverrides(video_vae=_vae_settings(args.vae)[0]).video_vae_filename
    saved = json.loads(args.workflow.read_text(encoding="utf-8"))
    vaes = _workflow_vaes(saved, selected_vae)
    model_name = args.model_file or MODEL
    encoder_name = args.encoder_file or ENCODER
    _require_model_files(
        model_root, (ModelGroup("unet", (model_name,)), ModelGroup("clip", (encoder_name,)), ModelGroup("vae", vaes))
    )
    _stage_source(saved, comfy, paths)
    return saved


def _workload_cases(args: argparse.Namespace, paths: RunPaths) -> tuple[tuple[str, LTXWorkflowOverrides], ...]:
    tile_group = TILE_STUDIES.get(args.study)
    spatial_tile, spatial_overlap = args.spatial_tile or (None, None)
    temporal_tile, temporal_overlap = args.temporal_tile or (None, None)
    video_vae, vae_decode = _vae_settings(args.vae)
    cases = (
        _tile_cases(tile_group)
        if tile_group
        else (
            (
                "saved",
                LTXWorkflowOverrides(
                    prompt=args.prompt,
                    seconds=args.seconds,
                    fps=args.fps,
                    resolution=args.resolution,
                    spatial_tile=spatial_tile,
                    spatial_overlap=spatial_overlap,
                    temporal_tile=temporal_tile,
                    temporal_overlap=temporal_overlap,
                    video_vae=video_vae,
                    vae_decode=vae_decode,
                ),
            ),
        )
    )
    if tile_group:
        matrix = [{"name": name, "settings": asdict(settings)} for name, settings in cases]
        (paths.artifacts / "tile-matrix.json").write_text(json.dumps(matrix, indent=2), encoding="utf-8")
        print(
            f"[PLAN] {len(cases)} tile configurations; {len(cases) * args.repeat} clips; original VAE only", flush=True
        )
    return cases


def _configuration_label(args: argparse.Namespace, arm: str, case_name: str) -> str:
    prefix = arm if args.study == "validation" else "user"
    label = f"{prefix}-m1-e1"
    if args.study in TILE_STUDIES:
        label += f"-{case_name}"
    return label


def _server_command(args: argparse.Namespace, python: Path, paths: RunPaths, flags: list[str]) -> list[str]:
    return [
        str(python),
        "main.py",
        *flags,
        "--listen",
        "127.0.0.1",
        "--port",
        str(args.port),
        "--disable-auto-launch",
        "--input-directory",
        str(paths.temp),
        "--output-directory",
        str(paths.artifacts / "videogen"),
        "--temp-directory",
        str(paths.temp / "comfy"),
    ]


def _launch_plan(
    args: argparse.Namespace,
    arm: str,
    label: str,
    case_name: str,
    python: Path,
    paths: RunPaths,
    case_settings: LTXWorkflowOverrides,
    saved: dict[str, Any],
) -> LaunchPlan:
    if args.study in LAUNCH_CASES:
        flags, overrides = _isolated_launch_options(args.study)
    elif args.study in TILE_STUDIES:
        flags, overrides = _validation_options("smart-memory-off-0111")
    elif args.study == "validation":
        flags, overrides = _validation_options(arm)
    else:
        flags, overrides = launch_options()
    command = _server_command(args, python, paths, flags)
    model_name = args.model_file or MODEL
    encoder_name = args.encoder_file or ENCODER
    settings = replace(
        case_settings,
        model=model_name,
        encoder=encoder_name,
        prefix=label,
        dynamic_vram=False if "--disable-dynamic-vram" in flags else True if "--enable-dynamic-vram" in flags else None,
    )
    graph = workflow(saved, settings)
    (paths.artifacts / f"{label}-prompt.json").write_text(json.dumps(graph, indent=2), encoding="utf-8")
    metadata = {
        "study": args.study,
        "launch_arm": arm,
        "model": model_name,
        "encoder": encoder_name,
        "command": command,
        "environment": overrides,
        "vae_decode": settings.vae_decode,
        "tile_case": case_name if args.study in TILE_STUDIES else None,
        "workflow_overrides": asdict(settings),
        "effective_settings": settings.effective_settings(graph, saved["extra"]["benchmark_controls"]),
        "workflow": str(args.workflow),
    }
    (paths.artifacts / f"{label}-launch.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return LaunchPlan(command, graph, metadata, overrides)


async def _generate_clips(
    args: argparse.Namespace,
    paths: RunPaths,
    results: list[dict[str, Any]],
    overall: tqdm[Any],
    session: aiohttp.ClientSession,
    base: str,
    process: subprocess.Popen[bytes],
    graph: dict[str, Any],
    metadata: dict[str, Any],
    startup: float,
    label: str,
) -> None:
    info = wait_object_info(base, process)
    (paths.artifacts / f"{label}-object-info.json").write_text(json.dumps(info), encoding="utf-8")
    missing = {n["class_type"] for n in graph.values()} - info.keys()
    if missing:
        raise RuntimeError(f"Missing ComfyUI nodes: {sorted(missing)}")
    startup_seconds = time.monotonic() - startup

    async def run_clip(clip_label: str, monitor: gpu_memory.GpuMemoryMonitor) -> dict[str, Any]:
        return await generate_workflow(session, base, graph, paths, clip_label, CLIP_TIMEOUT_SECONDS, monitor)

    def report_clip(clip_label: str, result: dict[str, Any], memory_note: str) -> None:
        del clip_label
        overall.write(
            f"[RESULT] {result['label']}: {result['seconds']:.2f}s; sampler {result['sampler_seconds']:.2f}s; {memory_note}"
        )
        overall.update(1)

    await run_repeats(args, paths, results, metadata, process, startup_seconds, label, run_clip, report_clip)


async def _run_configuration(
    args: argparse.Namespace,
    paths: RunPaths,
    results: list[dict[str, Any]],
    overall: tqdm[Any],
    comfy: Path,
    python: Path,
    base: str,
    saved: dict[str, Any],
    arm: str,
    case_name: str,
    case_settings: LTXWorkflowOverrides,
) -> None:
    import aiohttp

    label = _configuration_label(args, arm, case_name)
    command, graph, metadata, overrides = _launch_plan(args, arm, label, case_name, python, paths, case_settings, saved)
    if args.dry_run:
        overall.update(args.repeat)
        return
    check_ports(args.port)
    env = server_env(python, comfy, overrides)
    with (paths.logs / f"{label}-server.log").open("wb") as server_log:
        rocm_sdk_env(comfy, python, env, server_log)
        startup = time.monotonic()
        process = launch_process(comfy, command, env, server_log)
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
                await _generate_clips(
                    args, paths, results, overall, session, base, process, graph, metadata, startup, label
                )
        finally:
            stop_process(process)
            check_ports(args.port)


async def _benchmark(args: argparse.Namespace, paths: RunPaths, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from tqdm import tqdm

    comfy = project_cfg.COMFYUI_ROCM_DIR
    python = comfy / "python_env" / project_cfg.exe_name("python")
    model_root = project_cfg.DATA_DIR / "videogen"
    saved = _select_sources(args, comfy, model_root, paths)
    base = f"http://127.0.0.1:{args.port}"
    cases = _workload_cases(args, paths)
    arms = VALIDATION_CASES if args.study == "validation" else (args.study,)
    with tqdm(total=len(arms) * len(cases) * args.repeat, desc="Configurations", ascii=True, unit="clip") as overall:
        for arm, (case_name, case_settings) in itertools.product(arms, cases):
            await _run_configuration(
                args, paths, results, overall, comfy, python, base, saved, arm, case_name, case_settings
            )
    return results


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--study",
        choices=STUDIES,
        default="default",
        help="Experiment selector: wrapper default, validation arms, tile matrices, or an isolated launch case",
    )
    parser.add_argument(
        "--workload",
        nargs=3,
        metavar=("SECONDS", "FPS", "RESOLUTION"),
        help="Override clip duration, FPS and square-equivalent resolution",
    )
    parser.add_argument("--repeat", type=int, help="Clips per fresh process. Default 1, validation 2.")
    parser.add_argument(
        "--vae",
        choices=("saved", "diffusion", "untiled"),
        default="saved",
        help="Saved graph defaults, diffusion video VAE with tiled decode, or saved VAE with untiled decode",
    )
    parser.add_argument(
        "--spatial-tile", nargs=2, type=int, metavar=("SIZE", "OVERLAP"), help="Override spatial tile size and overlap"
    )
    parser.add_argument(
        "--temporal-tile",
        nargs=2,
        type=int,
        metavar=("SIZE", "OVERLAP"),
        help="Override temporal tile size and overlap",
    )
    parser.add_argument("--model-file", help="Override the LTX UNet filename")
    parser.add_argument("--encoder-file", help="Override the LTX text encoder filename")
    parser.add_argument("--prompt", help="Override the saved workflow prompt for this run")
    parser.add_argument("--port", type=int, default=BENCHMARK_PORT)
    parser.add_argument("--dry-run", action="store_true", help="Write graphs/commands without launching or generating")
    parser.add_argument("--no-vram-monitor", action="store_true", help="Disable sampled OS VRAM monitoring")
    parser.add_argument(
        "--terminal",
        action="store_true",
        help="Open a visible console window with the progress bar while this process waits",
    )
    return parser


def _parse_workload(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.workload is None:
        args.seconds = args.fps = args.resolution = None
        return
    try:
        args.seconds, args.fps, args.resolution = (
            float(args.workload[0]),
            int(args.workload[1]),
            int(args.workload[2]),
        )
    except ValueError:
        parser.error("workload must be numeric SECONDS FPS RESOLUTION")


def _resolve_tiles(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.vae == "untiled":
        parser.error("tile studies use only the original VAE with tiled decoding")
    if any(getattr(args, name, None) is not None for name in CONTROL_NAMES):
        parser.error("tile studies define their own workloads and tiles; omit workload/tile overrides")
    args.vae = "diffusion"


def _resolve_repeat(args: argparse.Namespace) -> None:
    if args.repeat is None:
        args.repeat = 2 if args.study == "validation" or args.study in TILE_STUDIES else 1


def _resolve_arguments(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    args.workflow = DEFAULT_WORKFLOW
    _parse_workload(parser, args)
    if args.study in TILE_STUDIES:
        _resolve_tiles(parser, args)
    _resolve_repeat(args)


def _validate_arguments(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.repeat < 1:
        parser.error("repeat must be positive")
    if args.seconds is not None and args.seconds <= 0:
        parser.error("seconds must be positive")
    if args.fps is not None and not 1 <= args.fps <= 120:
        parser.error("fps must be between 1 and 120")
    if args.resolution is not None and args.resolution < 32:
        parser.error("resolution must be at least 32")
    for name in ("spatial_tile", "temporal_tile"):
        value = getattr(args, name)
        if value is not None and value[0] <= 0:
            parser.error(f"{name} size must be positive")
        if value is not None and value[1] < 0:
            parser.error(f"{name} overlap must be nonnegative")
    if args.vae == "untiled" and (args.spatial_tile is not None or args.temporal_tile is not None):
        parser.error("tile overrides require tiled VAE decoding")


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    _resolve_arguments(parser, args)
    _validate_arguments(parser, args)
    paths = BenchmarkPaths(__file__).new_run()
    with report_run(
        paths, "ComfyUI LTX 2.5 video benchmark", "videogen", settings={**vars(args), "workflow": str(args.workflow)}
    ) as report:
        print(f"[OUTPUT] {paths.root}", flush=True)
        asyncio.run(_benchmark(args, paths, report.results))
        if args.dry_run:
            report.status = "dry-run"


if __name__ == "__main__":
    code = terminal.reexec_in_visible_console(
        "scripts.benchmarks.media_inputs.comfyui.comfyui_video", sys.argv[1:], "ComfyUI LTX 2.5 video benchmark"
    )
    if code is not None:
        raise SystemExit(code)
    consent.require(BENCHMARK_SECONDS)
    main()
