"""Select the external language-practice transcription backend."""

import subprocess
from pathlib import Path
from typing import Any, Protocol

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.asr import koboldcpp as gemma_kobold
from scripts.launchers.asr import whispercpp as whisper
from scripts.launchers.asr.llamacpp import gemma_audio
from scripts.launchers.asr.llamacpp import qwen3_asr as qwen_asr
from scripts.launchers.asr.llamacpp.audio_chat_backend import AudioChatBackend
from scripts.launchers.asr.llamacpp.module_api import AsrProbe
from scripts.launchers.asr.parakeetcpp.streaming_backend import CpuBackend
from scripts.launchers.asr.shared.resident_backend import ResidentBackend
from scripts.launchers.audiocpp import asr as audio_asr
from scripts.launchers.audiocpp import asr_qwen3


class TranscriptionBackend(AsrProbe, Protocol):
    def start(self) -> subprocess.Popen[Any] | None: ...
    def transcribe(
        self, body: bytes, content_type: str, headers: dict[str, str] | None = None
    ) -> tuple[bytes, str]: ...


def external(engine: profile_cfg.AsrStartupEngine | None) -> bool:
    """Whether a separate process transcribes. None means the stack has none, and embedded is Kobold's own."""
    return engine is not None and engine != profile_cfg.AsrStartupEngine.EMBEDDED


def backend(engine: profile_cfg.AsrStartupEngine | None = None) -> TranscriptionBackend:
    backends: dict[profile_cfg.AsrStartupEngine, TranscriptionBackend] = {
        profile_cfg.AsrStartupEngine.COHERE: ResidentBackend(speech_cfg.COHERE_ASR),
        profile_cfg.AsrStartupEngine.GRANITE: AudioChatBackend(speech_cfg.GRANITE_AUDIO_ASR),
        profile_cfg.AsrStartupEngine.AUDIOCPP: audio_asr,
        profile_cfg.AsrStartupEngine.NEMO: ResidentBackend(speech_cfg.NEMO_SPEECHCPP_ASR),
        profile_cfg.AsrStartupEngine.PARAKEET_STREAM: CpuBackend(),
        profile_cfg.AsrStartupEngine.SPEECHCPP: ResidentBackend(speech_cfg.SPEECHCPP_ASR),
        profile_cfg.AsrStartupEngine.PARAKEET_V3: ResidentBackend(speech_cfg.PARAKEETCPP_V3_ASR),
        profile_cfg.AsrStartupEngine.WHISPER_VULKAN: whisper,
        profile_cfg.AsrStartupEngine.QWEN3_ASR: qwen_asr,
        profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP: asr_qwen3,
        profile_cfg.AsrStartupEngine.GEMMA_AUDIO: gemma_audio,
        profile_cfg.AsrStartupEngine.GEMMA_KOBOLD: gemma_kobold,
    }
    return backends[engine or speech_cfg.ASR_SERVICE.engine]


def model(engine: profile_cfg.AsrStartupEngine | None = None) -> Path:
    return {
        profile_cfg.AsrStartupEngine.COHERE: ResidentBackend(speech_cfg.COHERE_ASR).model(),
        profile_cfg.AsrStartupEngine.GRANITE: speech_cfg.GRANITE_AUDIO_ASR.model,
        profile_cfg.AsrStartupEngine.NEMO: ResidentBackend(speech_cfg.NEMO_SPEECHCPP_ASR).model(),
        profile_cfg.AsrStartupEngine.PARAKEET_STREAM: CpuBackend().model(),
        profile_cfg.AsrStartupEngine.SPEECHCPP: ResidentBackend(speech_cfg.SPEECHCPP_ASR).model(),
        profile_cfg.AsrStartupEngine.PARAKEET_V3: ResidentBackend(speech_cfg.PARAKEETCPP_V3_ASR).model(),
        profile_cfg.AsrStartupEngine.AUDIOCPP: Path(
            audio_asr.speech_config(speech_cfg.AUDIOCPP_VAD.server_port)["models"][0]["path"]
        ),
        profile_cfg.AsrStartupEngine.WHISPER_VULKAN: speech_cfg.WHISPERCPP_ASR.model,
        profile_cfg.AsrStartupEngine.QWEN3_ASR: speech_cfg.QWEN3_ASR.model,
        profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP: Path(
            asr_qwen3.speech_config(speech_cfg.AUDIOCPP_VAD.server_port)["models"][0]["path"]
        ),
        profile_cfg.AsrStartupEngine.GEMMA_AUDIO: speech_cfg.GEMMA_AUDIO_ASR.model,
        profile_cfg.AsrStartupEngine.GEMMA_KOBOLD: speech_cfg.GEMMA_AUDIO_ASR.model,
    }[engine or speech_cfg.ASR_SERVICE.engine]
