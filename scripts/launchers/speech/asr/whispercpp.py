"""Standalone Vulkan Whisper lifecycle and shared transcription requests."""

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.runtime import gpu_selection
from scripts.launchers.shared.services import native
from scripts.launchers.speech.asr.shared import requests


def url() -> str:
    return native.service_url(speech_cfg.WHISPERCPP_ASR.port)


def ready() -> bool:
    return native.service_ready(speech_cfg.WHISPERCPP_ASR.port, strict=True)


def server_command(
    exe: Path, model: Path, port: int, threads: int, device: int | str, flash_attention: bool, language: str
) -> list[str]:
    return [
        str(exe),
        "-m",
        str(model),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-t",
        str(threads),
        "-p",
        "1",
        "-dev",
        str(device),
        "-fa" if flash_attention else "-nfa",
        "-l",
        language,
        "-bo",
        "-1",
        "-bs",
        "-1",
        "-ml",
        "100",
        "-sow",
        "-nt",
    ]


def command(settings: speech_cfg.WhispercppAsrStartupRequestSettings | None = None) -> list[str]:
    selected = speech_cfg.WHISPERCPP_ASR if settings is None else settings
    device = selected.device if selected.device is not None else gpu_selection.vulkan_peer_index()
    return server_command(
        selected.exe,
        selected.model,
        selected.port,
        selected.threads,
        device,
        selected.flash_attention,
        selected.language,
    )


def matching_server() -> bool:
    return native.matches(command())


def start(
    *,
    settings: speech_cfg.WhispercppAsrStartupRequestSettings | None = None,
    ready_probe: Callable[[], bool] | None = None,
    matching_probe: Callable[[], bool] | None = None,
    seams: native.StartupSeams | None = None,
) -> subprocess.Popen[Any] | None:
    selected = speech_cfg.WHISPERCPP_ASR if settings is None else settings
    if ready_probe is None:

        def ready_check() -> bool:
            return native.service_ready(selected.port, strict=True)

    else:
        ready_check = ready_probe
    if matching_probe is None:

        def matching_check() -> bool:
            return native.matches(command(selected))

    else:
        matching_check = matching_probe
    return native.start_server(
        command(selected),
        (selected.exe, selected.model),
        selected.port,
        "Whisper Vulkan",
        ready_check,
        matching_check,
        60,
        component_key="speech/asr/whispercpp",
        seams=seams,
    )


def transcription_body(body: bytes, content_type: str) -> tuple[bytes, str]:
    return requests.multipart_body(body, content_type, speech_cfg.WHISPERCPP_ASR.language)


def transcribe(
    body: bytes,
    content_type: str,
    headers: dict[str, str] | None = None,
    *,
    transport: requests.Transport | None = None,
    settings: speech_cfg.WhispercppAsrStartupRequestSettings | None = None,
) -> tuple[bytes, str]:
    selected = speech_cfg.WHISPERCPP_ASR if settings is None else settings
    base = native.service_url(selected.port)
    body, content_type = transcription_body(body, content_type)
    return requests.post(base + "/inference", body, content_type, headers, transport=transport)
