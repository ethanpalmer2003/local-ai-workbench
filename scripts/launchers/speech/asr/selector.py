"""Select the external language-practice transcription backend."""

import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.speech.asr import whispercpp as whisper
from scripts.launchers.speech.asr.llamacpp import gemma_audio
from scripts.launchers.speech.asr.llamacpp import qwen3_asr as qwen_asr
from scripts.launchers.speech.asr.llamacpp.module_api import AsrProbe
from scripts.launchers.speech.asr.parakeetcpp.streaming_backend import CpuBackend
from scripts.launchers.speech.asr.shared.resident_backend import ResidentBackend
from scripts.launchers.speech.both.audiocpp import asr as audio_asr
from scripts.launchers.speech.both.audiocpp import asr_qwen3


class TranscriptionBackend(AsrProbe, Protocol):
    def start(self) -> subprocess.Popen[Any] | None: ...
    def transcribe(
        self, body: bytes, content_type: str, headers: dict[str, str] | None = None
    ) -> tuple[bytes, str]: ...


def external(engine: profile_cfg.AsrStartupEngine | None) -> bool:
    """Whether a separate process transcribes. None means the stack has none."""
    return engine is not None


ResidentSettings = Mapping[profile_cfg.AsrStartupEngine, speech_cfg.ResidentAsrStartupSettings]


def backend(
    engine: profile_cfg.AsrStartupEngine | None = None, *, resident: ResidentSettings | None = None
) -> TranscriptionBackend:
    selected = resident or {}

    def settings_for(
        key: profile_cfg.AsrStartupEngine, default: speech_cfg.ResidentAsrStartupSettings
    ) -> speech_cfg.ResidentAsrStartupSettings:
        return selected.get(key, default)

    backends: dict[profile_cfg.AsrStartupEngine, TranscriptionBackend] = {
        profile_cfg.AsrStartupEngine.COHERE: ResidentBackend(
            settings_for(profile_cfg.AsrStartupEngine.COHERE, speech_cfg.COHERE_ASR)
        ),
        profile_cfg.AsrStartupEngine.AUDIOCPP: audio_asr,
        profile_cfg.AsrStartupEngine.NEMO: ResidentBackend(
            settings_for(profile_cfg.AsrStartupEngine.NEMO, speech_cfg.NEMO_SPEECHCPP_ASR)
        ),
        profile_cfg.AsrStartupEngine.PARAKEET_STREAM: CpuBackend(
            settings_for(profile_cfg.AsrStartupEngine.PARAKEET_STREAM, speech_cfg.PARAKEETCPP_STREAM_ASR)
        ),
        profile_cfg.AsrStartupEngine.SPEECHCPP: ResidentBackend(
            settings_for(profile_cfg.AsrStartupEngine.SPEECHCPP, speech_cfg.SPEECHCPP_ASR)
        ),
        profile_cfg.AsrStartupEngine.PARAKEET_V3: ResidentBackend(
            settings_for(profile_cfg.AsrStartupEngine.PARAKEET_V3, speech_cfg.PARAKEETCPP_V3_ASR)
        ),
        profile_cfg.AsrStartupEngine.PARAKEET_FLUID: ResidentBackend(
            settings_for(profile_cfg.AsrStartupEngine.PARAKEET_FLUID, speech_cfg.PARAKEETCPP_FLUID_ASR)
        ),
        profile_cfg.AsrStartupEngine.WHISPER_VULKAN: whisper,
        profile_cfg.AsrStartupEngine.QWEN3_ASR: qwen_asr,
        profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP: asr_qwen3,
        profile_cfg.AsrStartupEngine.GEMMA_AUDIO: gemma_audio,
    }
    return backends[engine or speech_cfg.ASR_SERVICE.engine]


def port(engine: profile_cfg.AsrStartupEngine | None = None) -> int:
    """The listener port of the selected ASR engine."""
    selected = engine or speech_cfg.ASR_SERVICE.engine
    return {
        profile_cfg.AsrStartupEngine.COHERE: speech_cfg.COHERE_ASR.port,
        profile_cfg.AsrStartupEngine.AUDIOCPP: speech_cfg.AUDIOCPP_VAD.server_port,
        profile_cfg.AsrStartupEngine.NEMO: speech_cfg.NEMO_SPEECHCPP_ASR.port,
        profile_cfg.AsrStartupEngine.PARAKEET_STREAM: speech_cfg.PARAKEETCPP_STREAM_ASR.port,
        profile_cfg.AsrStartupEngine.SPEECHCPP: speech_cfg.SPEECHCPP_ASR.port,
        profile_cfg.AsrStartupEngine.PARAKEET_V3: speech_cfg.PARAKEETCPP_V3_ASR.port,
        profile_cfg.AsrStartupEngine.PARAKEET_FLUID: speech_cfg.PARAKEETCPP_FLUID_ASR.port,
        profile_cfg.AsrStartupEngine.WHISPER_VULKAN: speech_cfg.WHISPERCPP_ASR.port,
        profile_cfg.AsrStartupEngine.QWEN3_ASR: speech_cfg.QWEN3_ASR.port,
        profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP: speech_cfg.AUDIOCPP_VAD.server_port,
        profile_cfg.AsrStartupEngine.GEMMA_AUDIO: speech_cfg.GEMMA_AUDIO_ASR.port,
    }[selected]


def model(engine: profile_cfg.AsrStartupEngine | None = None) -> Path:
    return {
        profile_cfg.AsrStartupEngine.COHERE: ResidentBackend(speech_cfg.COHERE_ASR).model(),
        profile_cfg.AsrStartupEngine.NEMO: ResidentBackend(speech_cfg.NEMO_SPEECHCPP_ASR).model(),
        profile_cfg.AsrStartupEngine.PARAKEET_STREAM: CpuBackend().model(),
        profile_cfg.AsrStartupEngine.SPEECHCPP: ResidentBackend(speech_cfg.SPEECHCPP_ASR).model(),
        profile_cfg.AsrStartupEngine.PARAKEET_V3: ResidentBackend(speech_cfg.PARAKEETCPP_V3_ASR).model(),
        profile_cfg.AsrStartupEngine.PARAKEET_FLUID: ResidentBackend(speech_cfg.PARAKEETCPP_FLUID_ASR).model(),
        profile_cfg.AsrStartupEngine.AUDIOCPP: Path(
            audio_asr.speech_config(speech_cfg.AUDIOCPP_VAD.server_port)["models"][0]["path"]
        ),
        profile_cfg.AsrStartupEngine.WHISPER_VULKAN: speech_cfg.WHISPERCPP_ASR.model,
        profile_cfg.AsrStartupEngine.QWEN3_ASR: speech_cfg.QWEN3_ASR.model,
        profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP: Path(
            asr_qwen3.speech_config(speech_cfg.AUDIOCPP_VAD.server_port)["models"][0]["path"]
        ),
        profile_cfg.AsrStartupEngine.GEMMA_AUDIO: speech_cfg.GEMMA_AUDIO_ASR.model,
    }[engine or speech_cfg.ASR_SERVICE.engine]
