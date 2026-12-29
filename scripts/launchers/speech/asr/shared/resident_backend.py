"""Resident file-transcription lifecycle from canonical ASR profiles."""

import json
import os
from collections.abc import Callable
from pathlib import Path

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from scripts.launchers.runtime import gpu_selection
from scripts.launchers.shared.services import native
from scripts.launchers.shared.transport.multipart import audio_upload
from scripts.launchers.speech.asr.shared import requests
from scripts.launchers.speech.asr.shared.resident_profiles import audio_config, build_server_command


class ResidentBackend:
    def __init__(self, settings: speech_cfg.ResidentAsrStartupSettings):
        self.settings = settings

    def url(self) -> str:
        return native.service_url(self.settings.port)

    def ready(self) -> bool:
        return native.service_ready(self.settings.port)

    def command(self) -> list[str]:
        command = build_server_command(self.settings.profile, self.settings.port)
        if "{config}" in command:
            path = (
                project_cfg.component(ASR_FILE_PROFILES[self.settings.profile].component).generated_dir
                / f"{self.settings.profile}-{self.settings.port}.json"
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(audio_config(self.settings.profile)), encoding="utf-8")
            command = [part.replace("{config}", str(path)) for part in command]
        return command

    def model(self) -> Path:
        return model_cfg.path(ASR_FILE_PROFILES[self.settings.profile].models[0])

    def start(self):
        profile = ASR_FILE_PROFILES[self.settings.profile]
        command = self.command()
        return native.start_server(
            command,
            [Path(command[0]), self.model()],
            self.settings.port,
            self.settings.profile,
            self.ready,
            lambda: native.matches(command),
            env=gpu_selection.resolve_env({**os.environ, **dict(profile.environment_overrides)}),
            component_key=profile.component,
        )

    def transcribe(
        self,
        body: bytes,
        content_type: str,
        headers: dict[str, str] | None = None,
        *,
        post: Callable[..., tuple[bytes, str]] | None = None,
    ) -> tuple[bytes, str]:
        """Offline Parakeet profiles auto-detect. their server does not implement language forcing."""
        request = requests.parse(body, content_type)
        if request.suppress_non_speech:
            raise ValueError("Non-speech token suppression is a Whisper-specific option")

        fields = {"response_format": "json"}
        if ASR_FILE_PROFILES[self.settings.profile].audio_family:
            fields["model"] = "benchmark-asr"
        if ASR_FILE_PROFILES[self.settings.profile].server_accepts_language:
            fields["language"] = request.language
        body, content_type = audio_upload(request.audio, fields)
        send = requests.post if post is None else post
        return send(self.url() + "/v1/audio/transcriptions", body, content_type, headers)
