"""Text-to-image versus image-to-image timing on one sd.cpp profile."""

import argparse
import base64
import io
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image

from scripts.benchmarks.media_inputs.sdcpp import sdcpp_backend_compare as backend_compare
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers import launch_util
from scripts.shared import consent
from scripts.shared.io.json_values import object_value

STRENGTH = 0.75


def _init_image_data() -> str:
    defaults = speech_cfg.SDCPP_REQUEST_DEFAULTS
    width, height = int(str(defaults["width"])), int(str(defaults["height"]))
    image = Image.linear_gradient("L").resize((width, height)).convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _mode_body(init_image: str | None, prompt: str) -> dict[str, Any]:
    body = backend_compare._request_body(prompt)
    if init_image is None:
        return body
    native = object_value(
        json.loads(body["prompt"].split("<sd_cpp_extra_args>")[1].split("</sd_cpp_extra_args>")[0]),
        "image mode extra args",
    )
    native["init_image"] = init_image
    native["strength"] = STRENGTH
    body["prompt"] = f"{prompt} <sd_cpp_extra_args>{json.dumps(native)}</sd_cpp_extra_args>"
    return body


def _launch(profile: str) -> tuple[Path, list[str], dict[str, str]]:
    directory = base_cfg.SDCPP_BUILDS["rocm"]
    options = {**base_cfg.SDCPP_SERVER_ARGS}
    if profile in base_cfg.SDCPP_MODEL_ARGS:
        options.pop("m", None)
        options.update(base_cfg.SDCPP_MODEL_ARGS[profile])
    else:
        options["m"] = base_cfg.SDCPP_MODELS[profile]
    command = [
        str(directory / project_cfg.exe_name("sd-server")),
        *launch_util.build_cli_args(options),
        "--listen-ip",
        "127.0.0.1",
        "--listen-port",
        str(backend_compare.PORT),
        "--rng",
        "cpu",
        "--threads",
        "8",
    ]
    return directory, command, backend_compare.subprocess_environment("rocm", directory)


def _mode_arm(profile: str, mode: str) -> Callable[[RunPaths, dict[str, Any], float], dict[str, Any]]:
    init_image = _init_image_data() if mode == "image" else None

    def run(output: RunPaths, context: dict[str, Any], deadline: float) -> dict[str, Any]:
        directory, command, env = _launch(profile)

        def warmup() -> dict[str, Any]:
            body = _mode_body(init_image, backend_compare.PROMPT + " Warmup view: sunset.")
            limit = min(150, deadline - time.monotonic())
            return backend_compare._image_request(body, output.artifacts / "warmup.png", limit)

        def measured(index: int) -> dict[str, Any]:
            prompt = backend_compare.PROMPT + f" View {index + 1}: gentle clouds."
            body = _mode_body(init_image, prompt)
            limit = min(150, deadline - time.monotonic())
            row = backend_compare._image_request(body, output.artifacts / f"image-{index}.png", limit)
            row["request"] = body
            return row

        return backend_compare.run_server_arm(
            mode,
            output,
            context,
            deadline,
            command,
            directory,
            env,
            lambda process, limit: backend_compare._await_ready(process, limit),
            warmup,
            measured,
            warmup_budget_seconds=120.0,
        )

    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", action="append", choices=("text", "image"), help="run only this arm (repeatable)")
    parser.add_argument("--resume", help="reuse completed arms from this existing run folder")
    parser.add_argument("--profile", choices=tuple(base_cfg.SDCPP_PROFILES), default=base_cfg.SDCPP_SERVICE.model)
    consent.flag(parser)
    args = parser.parse_args(argv)
    consent.require(BENCHMARK_SECONDS)
    context = backend_compare.preflight()
    output = BenchmarkPaths(__file__).new_run() if not args.resume else RunPaths(Path(args.resume).resolve())
    if args.resume:
        output.create()
    print(f"[OUTPUT] {output.root}", flush=True)
    deadline = time.monotonic() + 1500
    arms = [(mode, _mode_arm(args.profile, mode)) for mode in ("text", "image")]
    selected = [
        (name, lambda folder, run=run: run(folder, context, deadline))
        for name, run in arms
        if not args.arm or name in args.arm
    ]
    backend_compare.run_named_arms(
        output,
        "sdcpp/image_mode_compare",
        "image",
        {
            "execution_context": context,
            "profile": args.profile,
            "strength": STRENGTH,
            "repetitions": 2,
            "controls": (
                "same profile, prompt, seed sequence, sampler, steps, cfg and dimensions; "
                "fresh seed suffix per repetition"
            ),
            "limits": "ROCm sd.cpp only; OS caches not reset; sampled RAM/VRAM; no broad image-quality claim",
        },
        selected,
        resume=bool(args.resume),
    )


if __name__ == "__main__":
    main()
