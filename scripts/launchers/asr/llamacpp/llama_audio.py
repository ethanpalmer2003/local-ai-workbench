"""Shared llama.cpp audio-server plumbing for the ASR consumers."""

import subprocess
from collections.abc import Callable
from typing import Any

from scripts.config import launcher_speech as speech_cfg
from scripts.launchers import launch_util
from scripts.launchers.runtime import gpu_selection
from scripts.launchers.shared.services import native

COMPONENT_KEY = "asr/llamacpp"


class LlamaAudioBackend:
    """One llama.cpp audio server described by the settings it starts from."""

    def __init__(
        self,
        settings: speech_cfg.Qwen3AsrStartupRequestSettings | speech_cfg.GemmaAudioAsrStartupRequestSettings,
        *,
        alias: str,
        label: str,
    ) -> None:
        self.settings = settings
        self.alias = alias
        self.label = label
        self._device: str | None = None

    def resolved_device(self) -> str:
        """The device id for the tracked adapter, resolved once from this binary's own listing."""
        if self._device is None:
            self._device = gpu_selection.discrete_device_id(self.settings.exe)
        return self._device

    def url(self) -> str:
        return native.service_url(self.settings.port)

    def ready(self) -> bool:
        return native.service_ready(self.settings.port, strict=True)

    def command(self) -> list[str]:
        settings = self.settings
        return [
            str(settings.exe),
            "-m",
            str(settings.model),
            "--mmproj",
            str(settings.mmproj),
            "--host",
            "127.0.0.1",
            "--port",
            str(settings.port),
            "--alias",
            self.alias,
            "--device",
            self.resolved_device(),
            "-ngl",
            "999",
            "-fa",
            "on",
            "-c",
            str(settings.context_size),
            "--cache-type-k",
            "q8_0",
            "--cache-type-v",
            "q8_0",
            "-np",
            "1",
            "-t",
            str(settings.threads),
            "-n",
            str(settings.max_tokens),
            "--jinja",
        ]

    def matching_server(self) -> bool:
        return native.matches(self.command())

    def start(self, ready: Callable[[], bool], matching: Callable[[], bool]) -> subprocess.Popen[Any] | None:
        if launch_util.llama_server_running():
            print(f"[INFO] Existing llama.cpp chat session retained; {self.label} uses its configured port")
        settings = self.settings
        return native.start_server(
            self.command(),
            (settings.exe, settings.model, settings.mmproj),
            settings.port,
            self.label,
            ready,
            matching,
            component_key=COMPONENT_KEY,
        )
