"""Speech workflow profiles: which speech, inference and media parts a framework must provide."""

from dataclasses import dataclass
from enum import Enum

from scripts.config import local_overlay
from scripts.config.models import api as model_cfg
from scripts.config.models.catalog import SpeechClass, first_by_filename_prefix
from scripts.config.speech.both.audiocpp import server as audio_server


class KoboldcppSpeechStartupEngine(str, Enum):
    """Any AudioCpp model, including Supertonic. The old name stays for saved commands."""

    CONFIGURED = "configured"
    AUDIOCPP = "audiocpp"


class AsrStartupEngine(str, Enum):
    AUDIOCPP = "audiocpp-nemotron"
    NEMO = "nemo-speechcpp"
    PARAKEET_STREAM = "parakeetcpp-nemotron-streaming"
    SPEECHCPP = "speechcpp"
    PARAKEET_V3 = "parakeetcpp-v3"
    PARAKEET_FLUID = "parakeetcpp-fluid"
    WHISPER_VULKAN = "whispercpp-vulkan-fa"
    QWEN3_ASR = "llamacpp-qwen-1.7b"
    QWEN3_AUDIOCPP = "audiocpp-qwen3"
    GEMMA_AUDIO = "llamacpp-gemma-audio"
    COHERE = "audiocpp-cohere2"


AUDIOCPP_ASR_ENGINES = (AsrStartupEngine.AUDIOCPP, AsrStartupEngine.QWEN3_AUDIOCPP)


@dataclass(frozen=True)
class ProfileRequirements:
    """One workflow profile: the parts a framework must provide to be considered at all."""

    tts: SpeechClass
    asr: bool
    agent: bool


PROFILE_REQUIREMENTS = {
    "llm-tts": ProfileRequirements(SpeechClass.VOICE_DESIGN, asr=False, agent=False),
    "llm-tts-asr": ProfileRequirements(SpeechClass.FAST_MULTILINGUAL, asr=True, agent=False),
    "coding": ProfileRequirements(SpeechClass.NONE, asr=False, agent=True),
    "tool": ProfileRequirements(SpeechClass.NONE, asr=True, agent=False),
    "image": ProfileRequirements(SpeechClass.NONE, asr=False, agent=False),
    "videogen": ProfileRequirements(SpeechClass.NONE, asr=False, agent=False),
}
USAGE_PROFILES = ("standalone", "shared")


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
    """One workspace workflow's default speech stack, declared in a single place.

    Image generation this stack starts with: off, with
    (loaded alongside) or on-demand (swapped in)
    """

    profile: str
    framework: str
    asr_engine: AsrStartupEngine | None
    llm_model: str
    tts_model: str
    tts_voice: str
    image: str = "off"


SUPERTONIC_MODEL = model_cfg.ModelId.TTS_SUPERTONIC_3_Q8_0_GGUF.value
KOKORO_MODEL = model_cfg.ModelId.TTS_KOKORO_82M_MULTILINGUAL_Q8_0_GGUF.value

PRACTICE_LANGUAGES = ("en", "es", "fr", "ja", "de")


DEFAULT_MULTILINGUAL_LLM = model_cfg.ModelId.LLM_MULTILINGUAL_MODELS_GEMMA_4_E4B_IT_IQ4_XS_GGUF.value

DEFAULT_MULTILINGUAL_TTS = SUPERTONIC_MODEL
DEFAULT_LLM = local_overlay.setting("chat.llm", DEFAULT_MULTILINGUAL_LLM)
DEFAULT_TTS = local_overlay.setting("chat.tts.model", model_cfg.ModelId.TTS_BREEZE_TTS_2_Q4_0_GGUF.value)
DEFAULT_ASR = AsrStartupEngine.COHERE


def default_videogen_model() -> str:
    """Short name of the videogen video model, for lifecycle reporting."""
    video = first_by_filename_prefix("videogen", "unet/")
    return video.label.rsplit("/", 1)[-1].removesuffix(".gguf") if video else "LTX 2.5"


DEFAULT_SEED = 42
IMAGE_GENERATION_DEFAULTS = {
    "sdcpp": {"width": 832, "height": 1216, "steps": 20, "cfg_scale": 4.5, "seed": DEFAULT_SEED},
    "comfyui-image": {"width": 1024, "height": 1024, "steps": 20, "cfg_scale": 7.0, "seed": DEFAULT_SEED},
    "comfyui-flux3": {"width": 1024, "height": 1024, "steps": 16, "cfg_scale": 1.0, "seed": DEFAULT_SEED},
    "comfyui-qwen21": {"width": 1024, "height": 1024, "steps": 8, "cfg_scale": 1.0, "seed": DEFAULT_SEED},
}
VIDEO_GENERATION_DEFAULTS = {
    "comfyui-video": {"resolution": 480, "seconds": 5, "fps": 24, "seed": DEFAULT_SEED},
    "comfyui-minimax-h3": {"resolution": 544, "seconds": 10, "fps": 24, "seed": DEFAULT_SEED},
}
IMAGE_CHOICES = (
    ("sdcpp", "Nova3D", "sd.cpp"),
    ("comfyui-image", "Nova3D", "ComfyUI"),
    ("comfyui-flux3", "FLUX 3 Klein", "ComfyUI"),
    ("comfyui-qwen21", "Qwen-Image 2.1", "ComfyUI"),
)
VIDEO_CHOICES = (("comfyui-video", "LTX 2.5", "ComfyUI"), ("comfyui-minimax-h3", "MiniMax H3", "ComfyUI"))
DEFAULT_IMAGE_CHOICE = IMAGE_CHOICES[0][0]
DEFAULT_VIDEO_CHOICE = VIDEO_CHOICES[0][0]


def choice_label(value: str, choices: tuple[tuple[str, str, str], ...], fallback: str) -> str:
    """The display label for one configured media choice."""
    return next((label for key, label, _runtime in choices if key == value), fallback)


IMAGE_MODES = ("off", "with", "on-demand")
_CHAT_TTS_VOICE: str = local_overlay.default_voice()
_CHAT_IMAGE: str = local_overlay.setting("chat.image", "off")
KOBOLD_CHAT = SpeechWorkflowDefaults(
    profile="llm-tts",
    framework="koboldcpp",
    asr_engine=None,
    llm_model=DEFAULT_LLM,
    tts_model=DEFAULT_TTS,
    tts_voice=_CHAT_TTS_VOICE,
    image=_CHAT_IMAGE if _CHAT_IMAGE in IMAGE_MODES else "off",
)
_PRACTICE_IMAGE: str = local_overlay.setting("practice.image", "on-demand")
LANGUAGE_PRACTICE = SpeechWorkflowDefaults(
    profile="llm-tts-asr",
    framework="llamacpp",
    asr_engine=DEFAULT_ASR,
    llm_model=DEFAULT_MULTILINGUAL_LLM,
    tts_model=DEFAULT_MULTILINGUAL_TTS,
    tts_voice=audio_server.required_text_default(SUPERTONIC_MODEL, "voice_id"),
    image=_PRACTICE_IMAGE if _PRACTICE_IMAGE in IMAGE_MODES else "on-demand",
)
