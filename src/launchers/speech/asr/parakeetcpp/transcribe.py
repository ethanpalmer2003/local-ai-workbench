"""File transcription with the maintained Parakeet.cpp CPU or Vulkan release."""

import argparse
import os
import subprocess
from pathlib import Path

from src.config import launcher_speech as speech_cfg
from src.config.models import api as model_cfg
from src.launchers.runtime import gpu_selection
from src.shared.execution_context import require_native_execution


def _parser(settings: speech_cfg.ParakeetcppAsrStartupRequestSettings) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Input WAV file")
    parser.add_argument("--build", choices=("vulkan", "cpu"), default=settings.build)
    parser.add_argument("--profile", choices=("110m", "v3", "fluid"), default="110m")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--vad-model", type=Path, default=settings.vad_model)
    parser.add_argument("--no-vad", action="store_true")
    parser.add_argument("--timestamps", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def _profile_model(profile: str, settings: speech_cfg.ParakeetcppAsrStartupRequestSettings) -> Path:
    return {
        "110m": settings.model,
        "v3": model_cfg.path("asr/parakeet-tdt-0.6b-v3-q8_0/tdt-0.6b-v3-q8_0.gguf"),
        "fluid": model_cfg.path("asr/fluid-speech-pro-q8_0/fluid-speech-pro-q8_0.gguf"),
    }[profile]


def _command(
    args: argparse.Namespace, settings: speech_cfg.ParakeetcppAsrStartupRequestSettings, exe: Path, vad: bool
) -> list[str]:
    command = [str(exe), "transcribe", "--model", str(args.model), "--input", str(args.input)]
    command += ["--threads", str(settings.threads)]
    if vad:
        command += ["--vad", "--vad-model", str(args.vad_model)]
    if args.timestamps:
        command.append("--timestamps")
    if args.json:
        command.append("--json")
    return command


def main() -> int:
    """parakeet reads its device from the environment and cannot list devices itself."""
    settings = speech_cfg.PARAKEETCPP_ASR
    parser = _parser(settings)
    args = parser.parse_args()
    args.model = args.model or _profile_model(args.profile, settings)
    exe = settings.executable(args.build)
    vad = settings.vad and not args.no_vad
    required = [exe, args.input, args.model, *([args.vad_model] if vad else [])]
    for path in required:
        if not path.is_file():
            parser.error(f"Missing file: {path}")
    command = _command(args, settings, exe, vad)
    env = os.environ.copy()
    env["PARAKEET_DEVICE"] = "cpu" if args.build == "cpu" else gpu_selection.vulkan_peer_id()
    require_native_execution("Parakeet ASR")
    return subprocess.run(command, env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
