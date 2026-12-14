"""Speech workflow profiles: which speech, inference and media parts a framework must provide.

Each row answers the question a launcher asks before it starts a stack: does this framework carry the
parts this profile needs. Serving stacks, their ports and their engines stay with their launcher.
"""

from dataclasses import dataclass
from enum import Enum

from scripts.config import local_overlay
from scripts.config.models import api as model_cfg
from scripts.config.models.catalog import SpeechClass, models_for


class KoboldcppSpeechStartupEngine(str, Enum):
    CONFIGURED = "configured"
    # Any AudioCpp model, including Supertonic. The old name stays for saved commands.
    AUDIOCPP = "audiocpp"


class AsrStartupEngine(str, Enum):
    AUDIOCPP = "audiocpp-nemotron"
    NEMO = "nemo-speechcpp"
    PARAKEET_STREAM = "parakeetcpp-nemotron-streaming"
    SPEECHCPP = "speechcpp"
    PARAKEET_V3 = "parakeetcpp-v3"
    EMBEDDED = "embedded"
    WHISPER_VULKAN = "whispercpp-vulkan-fa"
    QWEN3_ASR = "llamacpp-qwen-1.7b"
    QWEN3_AUDIOCPP = "audiocpp-qwen3"
    GEMMA_AUDIO = "llamacpp-gemma-audio"
    GEMMA_KOBOLD = "koboldcpp-gemma-audio"
    COHERE = "audiocpp-cohere2"
    GRANITE = "llamacpp-granite-5-2b"


# Engines whose recognizer runs inside the practice AudioCpp server beside TTS
AUDIOCPP_ASR_ENGINES = (AsrStartupEngine.AUDIOCPP, AsrStartupEngine.QWEN3_AUDIOCPP)


@dataclass(frozen=True)
class ProfileRequirements:
    """One workflow profile: the parts a framework must provide to be considered at all."""

    tts: SpeechClass
    asr: bool
    agent: bool


# The six profiles this repository runs. The llm_tts profile needs voice-design speech, llm_tts_asr needs
#   ASR plus fast multilingual speech, coding needs an agent in front of the inference engine, tool covers the
#   non-user-facing helpers, and the media profiles carry image and video generation.
PROFILE_REQUIREMENTS = {
    "llm_tts": ProfileRequirements(SpeechClass.VOICE_DESIGN, asr=False, agent=False),
    "llm_tts_asr": ProfileRequirements(SpeechClass.FAST_MULTILINGUAL, asr=True, agent=False),
    "coding": ProfileRequirements(SpeechClass.NONE, asr=False, agent=True),
    "tool": ProfileRequirements(SpeechClass.NONE, asr=True, agent=False),
    "image": ProfileRequirements(SpeechClass.NONE, asr=False, agent=False),
    "video": ProfileRequirements(SpeechClass.NONE, asr=False, agent=False),
}
# one closed set for the flag every launcher accepts: a session either takes the GPU alone or
#   shares it with another running service
USAGE_PROFILES = ("standalone", "shared")


# Speech output each framework can actually provide. Lemonade pins its own kokoro-v1 in the
#   comparison. Its catalog also lists MOSS TTS, including a voice-design variant, which no
#   workflow here has exercised yet.
def tts_class_for(model: str) -> SpeechClass:
    """The speech class a TTS model declares in its catalog entry. Assets and unknown labels claim none."""
    try:
        declared = model_cfg.get(model).speech_class
    except KeyError:
        declared = None
    return SpeechClass(declared) if declared else SpeechClass.NONE


def model_fits_profile(profile: str, tts_model: str) -> bool:
    """True when the TTS model meets the profile's speech requirement. The vocabulary test is the caller."""
    required = PROFILE_REQUIREMENTS[profile].tts
    return required is SpeechClass.NONE or tts_class_for(tts_model) is required


@dataclass(frozen=True)
class SpeechWorkflowDefaults:
    """One workspace workflow's default speech stack, declared in a single place."""

    profile: str
    framework: str
    asr_engine: AsrStartupEngine | None
    llm_model: str
    tts_model: str
    tts_voice: str
    # Image generation this stack starts with: off, with (loaded alongside) or on-demand (swapped in)
    image: str = "off"


# A default may be replaced from the overlay, so the shipped stacks are checked against their profile's
#   speech requirement by the label vocabulary test, not on every dataclass change.


# Supertonic 3: one self-contained GGUF, 31 languages, preset voices M1-M5/F1-F5, no cloning.
SUPERTONIC_MODEL = model_cfg.ModelId.AUDIOCPP_SUPERTONIC_3_Q8_0.value
# Kokoro's multilingual package stays selectable but is not probed or benchmarked any more. The
#   compact and Q4 conversions and the PyTorch checkpoint are gone.
KOKORO_MODEL = model_cfg.ModelId.AUDIOCPP_KOKORO_AUDIOCPP_MULTILINGUAL_Q8_0.value

# The languages this workspace targets. The pinned corpus covers en/es/fr/ja. German was added from
#   live synthesis only. Speech lists put these first and keep the model's own order after them.
PRACTICE_LANGUAGES = ("en", "es", "fr", "ja", "de")


# The tracked multilingual chat model: the profile falls back to it and it heads the KoboldCpp allowlist, so a
#   clone with no overlay resolves a model it can download.
DEFAULT_MULTILINGUAL_LLM = model_cfg.ModelId.LLAMACPP_GEMMA_4_E4B_IT_IQ4_XS.value
DEFAULT_CHAT_MODEL = DEFAULT_MULTILINGUAL_LLM

# Named defaults: one value per pick, referenced by every stack and service that needs it, so the
#   same pick cannot drift between owners. A pick whose weights live only in the local overlay
#   resolves through its setting here: the public fallback stays downloadable and the overlay wins.
DEFAULT_MULTILINGUAL_TTS = SUPERTONIC_MODEL
DEFAULT_MULTILINGUAL_ASR = AsrStartupEngine.COHERE
DEFAULT_LLM = local_overlay.setting("chat.llm", DEFAULT_MULTILINGUAL_LLM)
DEFAULT_TTS = local_overlay.setting("chat.tts.model", model_cfg.ModelId.AUDIOCPP_BREEZE_TTS_2_Q4_0.value)
DEFAULT_ASR = AsrStartupEngine.COHERE
DEFAULT_IMAGEGEN = "nova3d-q4"


def default_video_model() -> str:
    """Short name of the active ComfyUI video model, for lifecycle reporting."""
    active = next(
        (
            row
            for row in models_for("video")
            if row.in_use and row.group == "comfyui" and (row.filename or "").startswith("unet/")
        ),
        None,
    )
    return active.label.split("/", 1)[-1] if active else "LTX 2.5"


# KOBOLD_CHAT: Gemma E4B chat on the tracked catalog. The overlay's `chat.llm` names the heavier
#   personal weights. Breeze voice-design TTS goes through the AudioCpp proxy, and there is no
#   external ASR. Design needs no reference clip, so the default voice comes from the tone instruction.
# A voice id from the overlay's defaults.yaml enables cloning. Without one, Breeze uses its own default.
# `chat.image` in that file attaches image generation to this stack without editing code.
IMAGE_MODES = ("off", "with", "on-demand")
_CHAT_TTS_VOICE: str = local_overlay.default_voice()
_CHAT_IMAGE: str = local_overlay.setting("chat.image", "off")
KOBOLD_CHAT = SpeechWorkflowDefaults(
    profile="llm_tts",
    framework="koboldcpp",
    asr_engine=None,
    llm_model=DEFAULT_LLM,
    tts_model=DEFAULT_TTS,
    tts_voice=_CHAT_TTS_VOICE,
    image=_CHAT_IMAGE if _CHAT_IMAGE in IMAGE_MODES else "off",
)
_PRACTICE_IMAGE: str = local_overlay.setting("practice.image", "on-demand")
# Language practice: Gemma chat, Supertonic TTS without cloning, and Cohere ASR. The practice page
#   needs automatic microphone turns and interim captions, which only a streaming engine provides.
#   This stack is the single practice default: runtime selection falls back to it when nothing is saved.
LANGUAGE_PRACTICE = SpeechWorkflowDefaults(
    profile="llm_tts_asr",
    framework="llamacpp",
    asr_engine=DEFAULT_MULTILINGUAL_ASR,
    llm_model=DEFAULT_MULTILINGUAL_LLM,
    tts_model=DEFAULT_MULTILINGUAL_TTS,
    tts_voice="F1",
    image=_PRACTICE_IMAGE if _PRACTICE_IMAGE in IMAGE_MODES else "on-demand",
)
