"""Resident CPU C API service for true paced Nemotron streams."""

import os
import sys
from pathlib import Path

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.shared.services import native
from scripts.launchers.speech.asr.shared.resident_backend import ResidentBackend


class CpuBackend(ResidentBackend):
    def __init__(self, settings: speech_cfg.ResidentAsrStartupSettings | None = None):
        super().__init__(speech_cfg.PARAKEETCPP_STREAM_ASR if settings is None else settings)

    def command(self) -> list[str]:
        return [
            sys.executable,
            "-m",
            "scripts.launchers.speech.asr.parakeetcpp.streaming_server",
            "--port",
            str(self.settings.port),
        ]

    def start(self):
        command = self.command()
        return native.start_server(
            command,
            [Path(sys.executable), speech_cfg.PARAKEETCPP_STREAM_LIBRARY, self.model()],
            self.settings.port,
            "Parakeet CPU Nemotron stream",
            self.ready,
            lambda: native.matches(command),
            env={**os.environ, "PYTHONPATH": str(project_cfg.BASE_DIR), "PARAKEET_DEVICE": "cpu"},
            component_key="speech/asr/parakeetcpp",
        )
