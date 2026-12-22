"""Speech and ASR settings, and the workflow defaults built on them."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from scripts.config import local_overlay, speaker_profiles
from scripts.config import project_config as project_cfg
from scripts.config.launcher_base import LLAMACPP_BUILDS, SDCPP_MODELS, GenericStartupServiceSettings, ServiceMode
from scripts.config.launcher_profiles import (
    DEFAULT_ASR,
    DEFAULT_MULTILINGUAL_LLM,
    KOBOLD_CHAT,
    KOKORO_MODEL,
    LANGUAGE_PRACTICE,
    SUPERTONIC_MODEL,
    AsrStartupEngine,
    KoboldcppSpeechStartupEngine,
)
from scripts.config.models import api as model_cfg
from scripts.config.shared import contexts
from scripts.config.speech.both.audiocpp import server as audio_server


class SharedTtsStreamingRequestTextMode(str, Enum):
    WHOLE = "whole"
    NARRATION = "narration"
    NARRATION_ON = "narration_on"
    BOUNDED = "bounded"
    SENTENCES = "sentences"


class SharedTtsStreamingRequestTransport(str, Enum):
    HTTP = "audio"
    SSE = "sse"


class SharedTtsStreamingRequestChunkPolicy(str, Enum):
    GROW = "grow"
    FIXED = "fixed"


@dataclass
class SharedTtsStreamingRequestSettings:
    """Browser playback and text submission. These fields are not sent to audio.cpp.

    Sent to audio.cpp with each streaming request.

    None uses the server's default. Support depends on the installed build.
    """

    playback_buffer_ms: int = 2000
    pcm_sample_rate: int = 24000
    text_mode: SharedTtsStreamingRequestTextMode = SharedTtsStreamingRequestTextMode.NARRATION
    text_limit: int = 400
    transport: SharedTtsStreamingRequestTransport = SharedTtsStreamingRequestTransport.HTTP
    stream_frames_per_event: int | None = None
    stream_lookahead_margin: int | None = None
    stream_chunk_policy: SharedTtsStreamingRequestChunkPolicy | None = None


@dataclass
class SharedAsrStartupServiceSettings:
    """Transcription gateway default: AudioCpp Cohere Transcribe 2.0 resident, measured 2026-12-09.

    ahead of Qwen3-ASR resident medians on the
    same clips in every language.
    """

    engine: AsrStartupEngine = DEFAULT_ASR
    host: str = "127.0.0.1"
    port: int = 8895


ASR_SERVICE = SharedAsrStartupServiceSettings()


@dataclass
class ResidentAsrStartupSettings:
    profile: str
    port: int


SPEECHCPP_ASR = ResidentAsrStartupSettings("speechcpp", 8897)
COHERE_ASR = ResidentAsrStartupSettings("audiocpp-cohere2", 8901)
NEMO_SPEECHCPP_ASR = ResidentAsrStartupSettings("nemo-speechcpp", 8899)
PARAKEETCPP_STREAM_ASR = ResidentAsrStartupSettings("parakeetcpp-nemotron-streaming", 8900)
PARAKEETCPP_STREAM_LIBRARY = project_cfg.component("speech/asr/parakeetcpp").framework_dir / "cpu-stream/parakeet.dll"
PARAKEETCPP_V3_ASR = ResidentAsrStartupSettings("parakeetcpp-v3", 8898)


@dataclass
class WhispercppAsrStartupRequestSettings:
    exe: Path = (
        project_cfg.component("speech/asr/whispercpp").framework_dir
        / "vulkan-build"
        / project_cfg.exe_name("whisper-server")
    )
    model: Path = model_cfg.path(model_cfg.ModelId.SPEECH_ASR_WHISPERCPP_LARGE_V3_TURBO_Q5_0)
    port: int = 8890
    threads: int = 4
    device: int | None = None
    flash_attention: bool = True
    language: str = "en"


WHISPERCPP_ASR = WhispercppAsrStartupRequestSettings()


@dataclass
class ParakeetcppAsrStartupRequestSettings:
    build: str = "vulkan"
    model: Path = model_cfg.path(model_cfg.ModelId.SPEECH_ASR_PARAKEETCPP_PARAKEET_TDT_0_6B_V3_Q8_0)
    vad_model: Path = model_cfg.path(model_cfg.ModelId.SPEECH_ASR_PARAKEETCPP_SILERO_VAD_F16)
    vad: bool = True
    threads: int = 4

    def executable(self, build: str) -> Path:
        return (
            project_cfg.component("speech/asr/parakeetcpp").framework_dir / build / project_cfg.exe_name("parakeet-cli")
        )


PARAKEETCPP_ASR = ParakeetcppAsrStartupRequestSettings()


@dataclass
class LlamaAsrStartupRequestSettings:
    build: str = "vulkan"
    model: Path = Path()
    mmproj: Path = Path()
    port: int = 8891
    context_size: int = contexts.ASR_LITE
    threads: int = 4
    max_tokens: int = 512

    @property
    def exe(self) -> Path:
        return LLAMACPP_BUILDS[self.build].bin_dir / project_cfg.exe_name("llama-server")


@dataclass
class Qwen3AsrStartupRequestSettings(LlamaAsrStartupRequestSettings):
    model: Path = model_cfg.path(model_cfg.ModelId.SPEECH_ASR_LLAMACPP_QWEN3_ASR_1_7B_Q8_0)
    mmproj: Path = model_cfg.path(model_cfg.ModelId.SPEECH_ASR_LLAMACPP_QWEN3_ASR_1_7B_MMPROJ_Q8_0)
    port: int = 8891


QWEN3_ASR = Qwen3AsrStartupRequestSettings()


@dataclass
class CohereAsrStartupRequestSettings(LlamaAsrStartupRequestSettings):
    model: Path = model_cfg.path(model_cfg.ModelId.SPEECH_ASR_LLAMACPP_COHERE_TRANSCRIBE_2_0_Q8_0)
    mmproj: Path = model_cfg.path(model_cfg.ModelId.SPEECH_ASR_LLAMACPP_COHERE_TRANSCRIBE_2_0_MMPROJ_Q8_0)
    port: int = 8893


LLAMACPP_COHERE_ASR = CohereAsrStartupRequestSettings()


@dataclass
class GemmaAudioAsrStartupRequestSettings(LlamaAsrStartupRequestSettings):
    model: Path = model_cfg.path(LANGUAGE_PRACTICE.llm_model)
    mmproj: Path = model_cfg.path(model_cfg.ModelId.LLAMACPP_UNSLOTH_GEMMA_4_E4B_IT_MMPROJ_BF16)
    port: int = 8892
    max_audio_seconds: float = 30.0


GEMMA_AUDIO_ASR = GemmaAudioAsrStartupRequestSettings()


@dataclass
class LlamacppLanguagePracticeStartupSettings:
    host: str = "127.0.0.1"
    port: int = 5003
    internal_port: int = 5004


LLAMACPP_PRACTICE = LlamacppLanguagePracticeStartupSettings()


@dataclass
class AudiocppSpeechStartupRequestSettings:
    """Request and runtime defaults every AudioCpp speech model shares.

    The server links eSpeak NG and MeCab for its own frontends, so both paths travel with any
    model launch. The language is the practice default a request falls back to.
    """

    language: str = "en-us"
    threads: int = 5
    espeak_dir: Path = project_cfg.component("speech/both/audiocpp/additions/espeak-ng").framework_dir / "eSpeak NG"
    mecab_library: Path = project_cfg.component("speech/both/audiocpp/additions/mecab").framework_dir / "libmecab.dll"


AUDIOCPP_SPEECH = AudiocppSpeechStartupRequestSettings()


@dataclass(frozen=True)
class SharedKokoroStartupRequestSettings:
    """Request defaults for Kokoro's own locale frontend: a voice id plus a negotiated language."""

    voice: str
    language: str


KOKORO_TTS = SharedKokoroStartupRequestSettings(
    voice=audio_server.required_text_default(KOKORO_MODEL, "voice"),
    language=audio_server.required_text_default(KOKORO_MODEL, "language"),
)


@dataclass(frozen=True)
class SharedSupertonicStartupRequestSettings:
    """Request defaults for the preset-voice Supertonic family. There is no cloning path."""

    voice: str = LANGUAGE_PRACTICE.tts_voice
    steps: int = 8
    speed: float = 1.05


SUPERTONIC_TTS = SharedSupertonicStartupRequestSettings()

TTS_FAMILY_DEFAULT_VOICE = {"kokoro_tts": KOKORO_TTS.voice, "supertonic": SUPERTONIC_TTS.voice}


@dataclass(frozen=True)
class AudiocppVadSettings:
    server_port: int = 8894
    model: Path = model_cfg.path(model_cfg.ModelId.SPEECH_ASR_AUDIOCPP_SILERO_VAD)
    threshold: float = 0.5
    silence_ms: int = 700
    pre_roll_ms: int = 300
    sample_rate: int = 16000
    frame_samples: int = 512
    max_turn_seconds: float = 30.0


AUDIOCPP_VAD = AudiocppVadSettings()


@dataclass
class KoboldcppStartupServiceSettings:
    """None is no transcription at all: the chat never transcribes, so the built-in.

    Whisper weight stays unloaded until a launcher asks for an engine.
    """

    exe: Path = project_cfg.KOBOLDCPP_EXE
    config: Path = project_cfg.component("koboldcpp").config_dir / "kobold_external_stack.kcpps"
    model: str = KOBOLD_CHAT.llm_model
    speech_engine: KoboldcppSpeechStartupEngine = KoboldcppSpeechStartupEngine.CONFIGURED
    transcription_engine: AsrStartupEngine | None = KOBOLD_CHAT.asr_engine
    streaming_ui: bool = True
    streaming_ui_port: int = 5001
    streaming_ui_host: str = "127.0.0.1"
    streaming_ui_path: str = ""


KOBOLDCPP_SERVICE = KoboldcppStartupServiceSettings()

KOBOLDCPP_ADMIN_PASSWORD = project_cfg.KOBOLD_ADMIN_PASSWORD


KOBOLDCPP_PORT: int = 5002

KOBOLDCPP_KCPPS_ARGS = {
    "port": KOBOLDCPP_PORT,
    "port_param": KOBOLDCPP_PORT,
    "host": "127.0.0.1",
    "contextsize": contexts.CHAT,
    "threads": 5,
    "usevulkan": [0],
    "quantkv": "q8_0",
    "reasoningeffort": "none",
    "splitmode": "layer",
}

KOBOLDCPP_CHAT_LABELS = (
    DEFAULT_MULTILINGUAL_LLM,
    *sorted((model.label for model in model_cfg.MODELS if model.group == "koboldcpp"), key=str.casefold),
)
KOBOLDCPP_MODELS = {
    label: model_cfg.path(label)
    for label in KOBOLDCPP_CHAT_LABELS
    if label in {model.label for model in model_cfg.MODELS}
}


def _model_settings(key: str) -> dict[str, dict[str, object]]:
    """Per-model launch settings from the overlay, keyed by catalog label."""
    configured = local_overlay.setting(key, {})
    if not isinstance(configured, dict):
        return {}
    return {
        str(label): dict(fields)
        for label, fields in configured.items()
        if isinstance(label, str) and isinstance(fields, dict)
    }


KOBOLDCPP_MODEL_KCPPS_OVERRIDES = _model_settings("chat.koboldcpp.args")
KOBOLDCPP_MODEL_SHARED_ARGS = _model_settings("chat.koboldcpp.shared_args")


def kobold_chat_model_label(model: str | None = None) -> str:
    """The configured chat model, or the first allowed one when the overlay weights are absent."""
    selected = KOBOLDCPP_SERVICE.model if model is None else model
    return selected if selected in KOBOLDCPP_MODELS else next(iter(KOBOLDCPP_MODELS))


def kobold_chat_model_path(model: str | None = None) -> Path:
    return KOBOLDCPP_MODELS[kobold_chat_model_label(model)]


def _sampler_defaults() -> dict[str, dict[str, float]]:
    """Overlay `chat.sampler`, per model label."""
    configured = local_overlay.setting("chat.sampler", {})
    if not isinstance(configured, dict):
        return {}
    merged: dict[str, dict[str, float]] = {}
    for label, fields in configured.items():
        if not isinstance(label, str) or not isinstance(fields, dict):
            continue
        numbers = {str(key): float(value) for key, value in fields.items() if isinstance(value, (int, float))}
        merged[label] = {**merged.get(label, {}), **numbers}
    return merged


MODEL_SAMPLER_DEFAULTS: dict[str, dict[str, float]] = _sampler_defaults()


AUDIOCPP_MODEL_REFERENCE_LIMITS: dict[str, float] = {}


class AudiocppModel(str, Enum):
    """not a catalog entry: the same weights, design task."""

    FISH_DRAMA3_Q2 = model_cfg.ModelId.SPEECH_TTS_AUDIOCPP_FISH_DRAMA3_Q2.value
    BREEZE_TTS = model_cfg.ModelId.SPEECH_TTS_AUDIOCPP_BREEZE_TTS_2_Q4_0.value
    BREEZE_DESIGN = "speech/tts/audiocpp/breeze-tts-2-q4_0-design"
    MING3_AUDIO = model_cfg.ModelId.SPEECH_TTS_AUDIOCPP_MING3_AUDIO_TINY_Q4_K.value
    SUPERTONIC_3 = SUPERTONIC_MODEL
    KOKORO_MULTILINGUAL = KOKORO_MODEL


BREEZE_MODELS = frozenset({AudiocppModel.BREEZE_TTS.value, AudiocppModel.BREEZE_DESIGN.value})


class VoiceId(str):
    @property
    def value(self) -> str:
        return str(self)


DEFAULT_AUDIOCPP_PROXY_VOICE = VoiceId(KOBOLD_CHAT.tts_voice)


@dataclass(kw_only=True)
class AudiocppStartupRequestServiceSettings(GenericStartupServiceSettings):
    """Server startup plus request defaults. Model and streaming_enabled affect both."""

    model: str
    streaming_enabled: bool = False

    voice: str
    streaming: SharedTtsStreamingRequestSettings = field(default_factory=SharedTtsStreamingRequestSettings)


AUDIOCPP_SERVICE = AudiocppStartupRequestServiceSettings(
    mode=ServiceMode.PROXY,
    enabled=True,
    listen_ip="127.0.0.1",
    port=8888,
    internal_port=8889,
    model=KOBOLD_CHAT.tts_model,
    voice=KOBOLD_CHAT.tts_voice,
    streaming_enabled=True,
)

AUDIOCPP_PROXY_ACCEPTED_MODELS = tuple(model.value for model in AudiocppModel)

LIVE_TESTED_TTS_MODELS = frozenset(
    {AudiocppModel.BREEZE_TTS.value, AudiocppModel.MING3_AUDIO.value, AudiocppModel.SUPERTONIC_3.value}
)
AUDIOCPP_PROXY_CLONE_VOICES: tuple[str, ...] = local_overlay.voice_ids()

AUDIOCPP_INPUT_DIR = local_overlay.voices_dir()


@dataclass
class AudiocppProxyRequestModelPreset:
    prepend: str = ""
    request_options: dict[str, object] = field(default_factory=dict)
    pcm_sample_rate: int | None = None
    playback_buffer_ms: int | None = None
    playback_note: str = ""
    streaming_supported: bool = True
    instruction_option: str | None = "instruction"


AUDIOCPP_PROXY_MODEL_PRESETS = {
    AudiocppModel.FISH_DRAMA3_Q2: AudiocppProxyRequestModelPreset(pcm_sample_rate=44100, playback_buffer_ms=4000),
    AudiocppModel.BREEZE_TTS: AudiocppProxyRequestModelPreset(
        request_options={"text_chunk_mode": "tag_aware"}, playback_buffer_ms=2000
    ),
    AudiocppModel.BREEZE_DESIGN: AudiocppProxyRequestModelPreset(
        request_options={"text_chunk_mode": "tag_aware"}, playback_buffer_ms=2000
    ),
    AudiocppModel.MING3_AUDIO: AudiocppProxyRequestModelPreset(
        pcm_sample_rate=44100,
        playback_note="Complete WAV only; streaming is unavailable for this model.",
        streaming_supported=False,
        instruction_option=None,
    ),
    AudiocppModel.SUPERTONIC_3: AudiocppProxyRequestModelPreset(pcm_sample_rate=44100, playback_buffer_ms=1000),
    AudiocppModel.KOKORO_MULTILINGUAL: AudiocppProxyRequestModelPreset(pcm_sample_rate=24000, playback_buffer_ms=1000),
}


@dataclass
class SharedTtsTextCleanupSettings:
    """Strings stripped from "input".

    Candidates: "*" (markdown emphasis shouldn't be read aloud),
      "." (caused unwanted Breeze pauses).

    Emoji filtering is Unicode-aware in shared/media/text_processing.py. Preserve other scripts.

    {regex: replacement} applied before the strips, so words never get glued
      (stripping "a\\u2014b" would give "ab")
    em/en dashes -> " ". Use ", " instead to turn them into a pause
    """

    strip_characters: list[str] = field(default_factory=lambda: ["`", "#", "<END>", "<START>"])

    strip_patterns: list[str] = field(default_factory=list)

    replace_patterns: dict[str, str] = field(default_factory=lambda: {r"\s*[\u2014\u2013]\s*": " "})


SHARED_TTS_TEXT_CLEANUP = SharedTtsTextCleanupSettings()


SDCPP_SAVE_OUTPUTS = True
SDCPP_OUTPUT_DIR = project_cfg.SDCPP_OUTPUT_DIR


SDCPP_NEGATIVE_PROMPT_LONG = (
    "extra digits, (particles, adversarial noise:1.2), multiple views, multiple angle, split view, grid view, "
    "two shot, outside border, picture frame, framed, border, letterboxed, pillarboxed, 2koma, modern, recent, "
    "old, oldest, cartoon, graphic, text, painting, crayon, graphite, abstract, glitch, deformed, mutated, ugly, "
    "disfigured, long body, lowres, bad anatomy, bad hands, missing fingers, extra fingers, extra digits, fewer "
    "digits, cropped, very displeasing, (worst quality, bad quality:1.2), sketch, jpeg artifacts, signature, "
    "watermark, username, (censored, bar censor, mosaic censor:1.2), simple background, conjoined, "
    "bad ai-generated"
)

SDCPP_REQUEST_DEFAULTS: dict[str, object] = {
    "sampler_name": "euler_a",
    "steps": 20,
    "clip_skip": 2,
    "cfg_scale": 4.5,
    "width": 832,
    "height": 1216,
    "seed": 446796035,
    "negative_prompt": "worst quality, low quality, bad anatomy, bad hands, missing fingers, extra fingers, deformed",
}


SDCPP_PROXY_ACCEPTED_MODELS = list(SDCPP_MODELS.keys())


@dataclass
class SdcppProxyRequestPromptSettings:
    """Style template and fallback subject come from the overlay, like the LoRAs below.

    The tracked defaults are empty, matching the ComfyUI workflow placeholder behavior.

    Comma-joined lora tags prepended to every prompt, e.g. "<lora:style:0.6>"
      Personal LoRAs live in the overlay. The repository default selects none.
    """

    prefix: str = local_overlay.setting("image.prefix", "")
    suffix: str = local_overlay.setting("image.suffix", "")
    default_inner_prompt: str = local_overlay.setting("image.prompt", "")

    lora_selections: str = local_overlay.setting("image.loras", "")

    @staticmethod
    def _lora_tags(loras: object, folder: Path | None = None) -> str:
        return ", ".join(
            f"<lora:{Path(str(row['file'])).stem}:{float(row['weight']):g}>"
            for row in speaker_profiles.lora_rows(loras, folder=folder)
        )

    def build(self, inner_prompt: str | None = None, loras: object = None, *, lora_folder: Path | None = None) -> str:
        inner = inner_prompt or self.default_inner_prompt
        tags = self._lora_tags(loras, lora_folder)
        return ", ".join(part for part in (tags, self.lora_selections, self.prefix, inner, self.suffix) if part)


SDCPP_PROXY_PROMPT = SdcppProxyRequestPromptSettings()


@dataclass(frozen=True)
class LemonadeStartupServiceSettings:
    """Lemonade's own server: one API in front of its llama.cpp, kokoro and sd.cpp backends.

    Lemonade keeps its settings in the user profile, not in this repository. A run
      points extra_models_dir at our weights and restores the file afterwards.
    """

    framework_dir: Path = project_cfg.component("lemonade_server").framework_dir
    port: int = 13305
    config: Path = Path.home() / ".config/lemonade/config.json"
    startup_timeout_s: float = 90.0

    @property
    def exe(self) -> Path:
        return self.framework_dir / "bin" / project_cfg.exe_name("LemonadeServer")


LEMONADE_SERVICE = LemonadeStartupServiceSettings()
