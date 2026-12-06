"""Speech, ASR and embeddings settings, and the workflow defaults built on them."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import cast

from scripts.config import local_overlay
from scripts.config import models as model_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.launcher_base import (
    LLAMACPP_BUILDS,
    SDCPP_MODELS,
    GenericStartupServiceSettings,
    ServiceMode,
    llamacpp_build,
)
from scripts.launchers.launcher_profiles import (
    DEFAULT_CHAT_MODEL,
    KOBOLD_CHAT,
    KOKORO_MODEL,
    LANGUAGE_PRACTICE,
    SUPERTONIC_MODEL,
    AsrStartupEngine,
    KoboldcppSpeechStartupEngine,
)

# - deliberate re-export: consumers read it as cfg.LLAMACPP_PROFILES
from scripts.launchers.llamacpp.llamacpp_profiles import LLAMACPP_BENCHMARK_PROFILES as LLAMACPP_BENCHMARK_PROFILES
from scripts.launchers.llamacpp.llamacpp_profiles import LLAMACPP_PROFILES as LLAMACPP_PROFILES

# --- SHARED TTS REQUEST SETTINGS (AUDIOCPP, KOBOLD LITE, TEST UI) ---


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
    # Browser playback and text submission. These fields are not sent to audio.cpp.
    playback_buffer_ms: int = 2000
    pcm_sample_rate: int = 24000
    text_mode: SharedTtsStreamingRequestTextMode = SharedTtsStreamingRequestTextMode.NARRATION
    text_limit: int = 400
    # Sent to audio.cpp with each streaming request.
    transport: SharedTtsStreamingRequestTransport = SharedTtsStreamingRequestTransport.HTTP
    # - None uses the server's default. Support depends on the installed build.
    stream_frames_per_event: int | None = None
    stream_lookahead_margin: int | None = None
    stream_chunk_policy: SharedTtsStreamingRequestChunkPolicy | None = None


# --- KOBOLDCPP SETTINGS ---


@dataclass
class SharedAsrStartupServiceSettings:
    # - Transcription gateway: one-shot files and voice-reference transcripts stay on llama.cpp,
    #   whose request is 1.8x faster than AudioCpp on the same model and needs no streaming.
    engine: AsrStartupEngine = AsrStartupEngine.QWEN3_ASR
    host: str = "127.0.0.1"
    port: int = 8895


ASR_SERVICE = SharedAsrStartupServiceSettings()


@dataclass
class ResidentAsrStartupSettings:
    profile: str
    port: int


SPEECHCPP_ASR = ResidentAsrStartupSettings("speechcpp", 8897)
COHERE_ASR = ResidentAsrStartupSettings("audiocpp-cohere", 8901)
NEMO_SPEECHCPP_ASR = ResidentAsrStartupSettings("nemo-speechcpp", 8899)
PARAKEETCPP_STREAM_ASR = ResidentAsrStartupSettings("parakeetcpp-nemotron-streaming", 8900)
PARAKEETCPP_STREAM_LIBRARY = project_cfg.component("asr/parakeetcpp").framework_dir / "cpu-stream/parakeet.dll"
PARAKEETCPP_V3_ASR = ResidentAsrStartupSettings("parakeetcpp-v3", 8898)


@dataclass
class WhispercppAsrStartupRequestSettings:
    exe: Path = project_cfg.component("asr/whispercpp").framework_dir / "vulkan-build/whisper-server.exe"
    model: Path = model_cfg.path(model_cfg.ModelId.ASR_WHISPERCPP_LARGE_V3_TURBO_Q5_0)
    port: int = 8890
    threads: int = 4
    device: int | None = None
    flash_attention: bool = True
    language: str = "en"


WHISPERCPP_ASR = WhispercppAsrStartupRequestSettings()


@dataclass
class ParakeetcppAsrStartupRequestSettings:
    build: str = "vulkan"
    model: Path = model_cfg.path(model_cfg.ModelId.ASR_PARAKEETCPP_PARAKEET_TDT_CTC_110M_Q8_0)
    vad_model: Path = model_cfg.path(model_cfg.ModelId.ASR_PARAKEETCPP_SILERO_VAD_F16)
    vad: bool = True
    threads: int = 4

    def executable(self, build: str) -> Path:
        return project_cfg.component("asr/parakeetcpp").framework_dir / build / "parakeet-cli.exe"


PARAKEETCPP_ASR = ParakeetcppAsrStartupRequestSettings()


@dataclass
class Qwen3AsrStartupRequestSettings:
    build: str = "vulkan"
    model: Path = model_cfg.path(model_cfg.ModelId.ASR_LLAMACPP_QWEN3_ASR_1_7B_Q8_0)
    mmproj: Path = model_cfg.path(model_cfg.ModelId.ASR_LLAMACPP_QWEN3_ASR_1_7B_MMPROJ_Q8_0)
    port: int = 8891
    context_size: int = 8192
    threads: int = 4
    max_tokens: int = 512

    @property
    def exe(self) -> Path:
        return LLAMACPP_BUILDS[self.build].bin_dir / "llama-server.exe"


QWEN3_ASR = Qwen3AsrStartupRequestSettings()


@dataclass
class GemmaAudioAsrStartupRequestSettings:
    build: str = "vulkan"
    model: Path = model_cfg.path(LANGUAGE_PRACTICE.llm_model)
    mmproj: Path = model_cfg.path(model_cfg.ModelId.LLAMACPP_GEMMA_4_E4B_IT_MMPROJ_Q8_0)
    port: int = 8892
    context_size: int = 8192
    threads: int = 4
    max_tokens: int = 512
    max_audio_seconds: float = 30.0

    @property
    def exe(self) -> Path:
        return LLAMACPP_BUILDS[self.build].bin_dir / "llama-server.exe"


GEMMA_AUDIO_ASR = GemmaAudioAsrStartupRequestSettings()
GRANITE_AUDIO_ASR = GemmaAudioAsrStartupRequestSettings(
    model=model_cfg.path(model_cfg.ModelId.ASR_LLAMACPP_GRANITE_SPEECH_5_0_2B_Q8_0),
    mmproj=model_cfg.path(model_cfg.ModelId.ASR_LLAMACPP_GRANITE_SPEECH_5_0_2B_MMPROJ_F16),
    port=8902,
)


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
    espeak_dir: Path = project_cfg.component("audiocpp/additions/espeak-ng").framework_dir / "eSpeak NG"
    mecab_library: Path = project_cfg.component("audiocpp/additions/mecab").framework_dir / "libmecab.dll"


AUDIOCPP_SPEECH = AudiocppSpeechStartupRequestSettings()


@dataclass(frozen=True)
class SharedKokoroStartupRequestSettings:
    """Request defaults for Kokoro's own locale frontend: a voice id plus a negotiated language."""

    voice: str = "af_heart"
    language: str = "en-us"


KOKORO_TTS = SharedKokoroStartupRequestSettings()


@dataclass(frozen=True)
class SharedSupertonicStartupRequestSettings:
    """Request defaults for the preset-voice Supertonic family. There is no cloning path."""

    voice: str = LANGUAGE_PRACTICE.tts_voice
    steps: int = 8
    speed: float = 1.05


SUPERTONIC_TTS = SharedSupertonicStartupRequestSettings()

# - Each TTS family takes its own request fields: Kokoro negotiates a locale frontend per request,
#   while Supertonic reads the language from the text and takes only a preset voice id.
# - a model that ships named voices speaks one of them. Only the reference families clone, and the light
#   Ming checkpoint offers both a preset speaker and a cloned reference
# - Ming's packaged spec declares four speakers and no default, so the recorded benchmark arm's pick stands
TTS_FAMILY_DEFAULT_VOICE = {"kokoro_tts": KOKORO_TTS.voice, "supertonic": SUPERTONIC_TTS.voice, "ming3_tts": "US_James"}


@dataclass(frozen=True)
class AudiocppVadSettings:
    server_port: int = 8894
    model: Path = model_cfg.path(model_cfg.ModelId.AUDIOCPP_SILERO_VAD)
    threshold: float = 0.5
    silence_ms: int = 700
    pre_roll_ms: int = 300
    sample_rate: int = 16000
    frame_samples: int = 512
    max_turn_seconds: float = 30.0


AUDIOCPP_VAD = AudiocppVadSettings()


@dataclass
class KoboldcppStartupServiceSettings:
    exe: Path = project_cfg.KOBOLDCPP_FRAMEWORK_DIR / "koboldcpp-nocuda.exe"
    config: Path = project_cfg.component("koboldcpp").config_dir / "kobold_external_stack.kcpps"
    model: str = KOBOLD_CHAT.llm_model
    speech_engine: KoboldcppSpeechStartupEngine = KoboldcppSpeechStartupEngine.CONFIGURED
    # - None is no transcription at all: the character chat never transcribes, so the built-in
    #   Whisper weight stays unloaded until a launcher asks for an engine.
    transcription_engine: AsrStartupEngine | None = KOBOLD_CHAT.asr_engine
    streaming_ui: bool = True
    streaming_ui_port: int = 5001
    streaming_ui_host: str = "0.0.0.0"
    streaming_ui_path: str = ""


KOBOLDCPP_SERVICE = KoboldcppStartupServiceSettings()

# - Admin password stays out of the tracked config and out of service snapshots. Set
#   KOBOLD_ADMIN_PASSWORD in scripts/.env.
KOBOLDCPP_ADMIN_PASSWORD = project_cfg.KOBOLD_ADMIN_PASSWORD


# Native Kobold process/model configuration.
KOBOLDCPP_KCPPS_ARGS = {
    "port": 5002,
    "port_param": 5002,
    "host": "127.0.0.1",
    "contextsize": 16384,
    "threads": 5,
    "usevulkan": [0],
    "quantkv": "q8_0",
    "reasoningeffort": "none",
    "splitmode": "layer",
    "whispermodel": str(model_cfg.path(model_cfg.ModelId.ASR_WHISPERCPP_LARGE_V3_TURBO_Q5_0)),
}

# - The port the server listens on. Typed so callers need not narrow the kcpps mapping
KOBOLDCPP_PORT: int = cast(int, KOBOLDCPP_KCPPS_ARGS["port"])

# - KoboldCpp chat allowlist: the tracked default plus every koboldcpp registry label.
#   Personal weights stay in the overlay, so the allowlist follows the registry instead of naming models.
KOBOLDCPP_CHAT_LABELS = (
    DEFAULT_CHAT_MODEL,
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


# - Per-model KoboldCpp arguments live in the overlay (`chat.koboldcpp.args`). The shared GPU
#   profile adds `chat.koboldcpp.shared_args` on top of them.
KOBOLDCPP_MODEL_KCPPS_OVERRIDES = _model_settings("chat.koboldcpp.args")
KOBOLDCPP_MODEL_SHARED_ARGS = _model_settings("chat.koboldcpp.shared_args")


def kobold_chat_model_label() -> str:
    """The configured chat model, or the first allowed one when the overlay weights are absent."""
    return KOBOLDCPP_SERVICE.model if KOBOLDCPP_SERVICE.model in KOBOLDCPP_MODELS else next(iter(KOBOLDCPP_MODELS))


def kobold_chat_model_path() -> Path:
    return KOBOLDCPP_MODELS[kobold_chat_model_label()]


# - Per-model sampler defaults for the external llama.cpp arm come from the overlay's `chat.sampler`:
#   keys are catalog labels, values are llama-server flags applied when a request omits them, so an
#   explicit UI value still wins. The native KoboldCpp arm has no server-side sampler knob.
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


# - AudioCpp model sampler/limit facts the vendor config does not state. Ming's TTS checkpoint has a
#   512-position context: a 13.6 s reference passes and 27.9 s fails with "Ming prompt exhausts the
#   512-position context", so 20 s is the cap the comparison and the proxy both read.
AUDIOCPP_MODEL_REFERENCE_LIMITS: dict[str, float] = {model_cfg.ModelId.AUDIOCPP_MING3_TTS_0_5B_Q8_0.value: 20.0}

# AUDIOCPP (AUDIOCPP TTS + STT) SETTINGS


# --- core: applies in both "server" and "proxy" mode ---


# - "server" = audiocpp_server.exe only (no wrapping)
# - "proxy"  = audiocpp_server.exe + model/voice-validating proxy (audiocpp_proxy.py)
class AudiocppModel(str, Enum):
    FISH_DRAMA3_Q2 = model_cfg.ModelId.AUDIOCPP_FISH_DRAMA3_Q2.value
    BREEZE_TTS = model_cfg.ModelId.AUDIOCPP_BREEZE_TTS_2_Q4_0.value
    BREEZE_DESIGN = "audiocpp/breeze-tts-2-q4_0-design"  # not a catalog entry: the same weights, design task
    MING3_TTS = model_cfg.ModelId.AUDIOCPP_MING3_TTS_0_5B_Q8_0.value
    MING3_AUDIO = model_cfg.ModelId.AUDIOCPP_MING3_AUDIO_TINY_Q4_K.value
    SUPERTONIC_3 = SUPERTONIC_MODEL
    KOKORO_MULTILINGUAL = KOKORO_MODEL


# - Both entries load the same weights. Only the default task differs.
BREEZE_MODELS = frozenset({AudiocppModel.BREEZE_TTS.value, AudiocppModel.BREEZE_DESIGN.value})


# - Voice ids come from the local overlay (`scripts/config/local_overlay.py`). The repo ships none.
#   A VoiceId keeps the old `.value` call sites working now that the enum is gone.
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
    listen_ip="0.0.0.0",
    port=8888,
    internal_port=8889,
    model=KOBOLD_CHAT.tts_model,
    voice=KOBOLD_CHAT.tts_voice,
    streaming_enabled=True,
)

AUDIOCPP_PROXY_ACCEPTED_MODELS = tuple(model.value for model in AudiocppModel)

# - Which selectable TTS models a live arm actually exercises: the AudioCpp launcher arm speaks with
#   Breeze, the practice arms and the Gemma probe speak with Supertonic, and the `ming3-tts` backend
#   probe speaks with Ming. Every other selectable model is listed as untested, so a selection screen
#   can separate them. Adding a live arm means adding its model here in the same change.
LIVE_TESTED_TTS_MODELS = frozenset(
    {AudiocppModel.BREEZE_TTS.value, AudiocppModel.MING3_TTS.value, AudiocppModel.SUPERTONIC_3.value}
)
AUDIOCPP_PROXY_CLONE_VOICES: tuple[str, ...] = local_overlay.voice_ids()

AUDIOCPP_INPUT_DIR = local_overlay.voices_dir()  # voice samples. The accessor honours AI_VOICES_DIR

# --- proxy only: model presets ---


@dataclass
class AudiocppProxyRequestModelPreset:
    prepend: str = ""
    request_options: dict[str, object] = field(default_factory=dict)
    pcm_sample_rate: int | None = None
    playback_buffer_ms: int | None = None
    playback_note: str = ""
    streaming_supported: bool = True
    instruction_option: str | None = "instruction"


# - Optional per-model request behavior. Models without a preset pass through
# - Tone tags and the optional default instruction live in tts_text_processing.py.
# - Breeze chunk modes: "default" uses word-based splitting. "tag_aware" keeps tags intact.
#   The preset selects the proxy default, and request options can override it with either mode.
AUDIOCPP_PROXY_MODEL_PRESETS = {
    AudiocppModel.FISH_DRAMA3_Q2: AudiocppProxyRequestModelPreset(pcm_sample_rate=44100, playback_buffer_ms=4000),
    AudiocppModel.BREEZE_TTS: AudiocppProxyRequestModelPreset(
        request_options={"text_chunk_mode": "tag_aware"}, playback_buffer_ms=2000
    ),
    AudiocppModel.BREEZE_DESIGN: AudiocppProxyRequestModelPreset(
        request_options={"text_chunk_mode": "tag_aware"}, playback_buffer_ms=2000
    ),
    AudiocppModel.MING3_TTS: AudiocppProxyRequestModelPreset(
        pcm_sample_rate=44100, playback_buffer_ms=1000, instruction_option="instruct"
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


# --- shared proxy behavior: text cleanup (streaming + buffered) ---
@dataclass
class SharedTtsTextCleanupSettings:
    # - Strings stripped from "input"
    # - Candidates: "*" (markdown emphasis shouldn't be read aloud),
    #   "." (caused unwanted Breeze pauses)
    strip_characters: list[str] = field(default_factory=lambda: ["`", "#", "<END>", "<START>"])

    # Emoji filtering is Unicode-aware in shared/media/text_processing.py. Preserve other scripts.
    strip_patterns: list[str] = field(default_factory=list)

    # - {regex: replacement} applied before the strips, so words never get glued
    #   (stripping "a\u2014b" would give "ab")
    # - em/en dashes -> " ". Use ", " instead to turn them into a pause
    replace_patterns: dict[str, str] = field(default_factory=lambda: {r"\s*[\u2014\u2013]\s*": " "})


SHARED_TTS_TEXT_CLEANUP = SharedTtsTextCleanupSettings()


# - Warmup makes model VRAM usage visible before the first request
# - Uses the same clone reference as normal requests


# SDCPP (image gen) SETTINGS


# --- core: applies in both "server" and "proxy" mode ---


# - sd-server startup settings live beside the llama.cpp ones in launcher_base

# - Optional: when set, every generated image is written here in both proxy
#   and standalone server mode (server mode runs a pass-through proxy to do it)
# - Set SDCPP_SAVE_OUTPUTS=False to disable
SDCPP_SAVE_OUTPUTS = True
SDCPP_OUTPUT_DIR = project_cfg.OUTPUT_DIR / "images" / "sdcpp"

# - Raw args passed straight to sd-server.exe on startup. The table lives in launcher_base

# - Generation parameters injected by the proxy into the API request
# - Keys are the exact JSON field names sd-server.exe accepts (verified
#   against the binary: negative_prompt, clip_skip, cfg_scale, sampler_name)
# Generation defaults, overridden by explicit incoming values.
SDCPP_REQUEST_DEFAULTS: dict[str, object] = {
    "sampler_name": "euler_a",
    "steps": 20,
    "clip_skip": 2,
    "cfg_scale": 4.5,
    "width": 832,
    "height": 1216,
    "seed": 446796035,
    "negative_prompt": (
        "extra digits, (particles, adversarial noise:1.2), multiple views, multiple angle, split view, grid view, "
        "two shot, outside border, picture frame, framed, border, letterboxed, pillarboxed, 2koma, modern, recent, "
        "old, oldest, cartoon, graphic, text, painting, crayon, graphite, abstract, glitch, deformed, mutated, ugly, "
        "disfigured, long body, lowres, bad anatomy, bad hands, missing fingers, extra fingers, extra digits, fewer "
        "digits, cropped, very displeasing, (worst quality, bad quality:1.2), sketch, jpeg artifacts, signature, "
        "watermark, username, (censored, bar censor, mosaic censor:1.2), simple background, conjoined, "
        "bad ai-generated"
    ),
}


# --- proxy only: request validation & prompt building ---

# - Allowed incoming "model" values. Anything else falls back to
#   ACTIVE_SDCPP_MODEL
# - Only enforced when SDCPP_MODE == "proxy"
SDCPP_PROXY_ACCEPTED_MODELS = list(SDCPP_MODELS.keys())


@dataclass
class SdcppProxyRequestPromptSettings:
    # - Style scaffolding around the subject. Matches the reference prompt for this model
    prefix: str = (
        "masterpiece, best quality, amazing quality, 4k, very aesthetic, high resolution, ultra-detailed, "
        "absurdres, newest, esthetic, scenery, 3d, rendered, dispersion \\(optics\\), prism, anaglyph"
    )
    suffix: str = (
        "dramatic shadow, depth of field, vignetting, dappled sunlight, lens flare, backlighting, volumetric lighting"
    )

    # - Fallback subject when the request carries no prompt. The overlay may replace it
    default_inner_prompt: str = local_overlay.setting(
        "image.prompt", "a person standing outdoors in soft daylight, full body"
    )

    # - Comma-joined lora tags prepended to every prompt, e.g. "<lora:style:0.6>"
    #   Personal LoRAs live in the overlay. The repository default selects none.
    lora_selections: str = local_overlay.setting("image.loras", "")

    def build(self, inner_prompt: str | None = None) -> str:
        inner = inner_prompt or self.default_inner_prompt
        return ", ".join(part for part in (self.lora_selections, self.prefix, inner, self.suffix) if part)


SDCPP_PROXY_PROMPT = SdcppProxyRequestPromptSettings()


# --- LEMONADE SERVER SETTINGS ---


@dataclass(frozen=True)
class LemonadeStartupServiceSettings:
    """Lemonade's own server: one API in front of its llama.cpp, kokoro and sd.cpp backends."""

    framework_dir: Path = project_cfg.component("lemonade_server").framework_dir
    port: int = 13305
    # - Lemonade keeps its settings in the user profile, not in this repository. A run
    #   points extra_models_dir at our weights and restores the file afterwards.
    config: Path = Path.home() / ".config/lemonade/config.json"
    startup_timeout_s: float = 90.0

    @property
    def exe(self) -> Path:
        return self.framework_dir / "bin/LemonadeServer.exe"


LEMONADE_SERVICE = LemonadeStartupServiceSettings()


# --- EMBEDDING SERVER SETTINGS ---


@dataclass
class EmbeddingsServerSettings:
    """llama.cpp serving one embedding model, used by the documentation duplicate check.

    The build follows the llama.cpp default unless `LLAMACPP_EMBEDDINGS_BUILD` names another one, and
    its build-specific environment comes with it, such as the ROCm entry hiding the Ryzen iGPU.
    """

    model: Path = model_cfg.path(model_cfg.ModelId.EMBEDDINGS_EMBEDDINGGEMMA_2_Q8_0)
    port: int = 8791
    context: int = 4096
    batch: int = 4096
    pooling: str = "mean"
    startup_timeout_s: float = 90.0

    @property
    def build(self) -> str:
        return llamacpp_build("embeddings")

    @property
    def exe(self) -> Path:
        return LLAMACPP_BUILDS[self.build].bin_dir / "llama-server.exe"

    @property
    def env(self) -> dict[str, str | None]:
        return dict(LLAMACPP_BUILDS[self.build].env)


EMBEDDINGS_SERVER = EmbeddingsServerSettings()
