"""File/live ASR CLI profiles. Model identities and install paths have one owner.

AudioCpp's fastest Qwen session settings. The spec's cuda_perf preset is CUDA-gated, so the
equivalent Vulkan options are selected explicitly. Faster on both corpus clips with unchanged text.
3 s streaming windows are the first that keep a clause boundary intact. 2 s fragments sentences
"""

from dataclasses import dataclass
from pathlib import Path

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.shared.platform import api as platform_api


@dataclass(frozen=True)
class FileAsrProfile:
    component: str
    executable: Path
    arguments: tuple[str, ...]
    models: tuple[str, ...]
    modes: dict[str, tuple[str, ...]]
    default_mode: str = "offline"
    languages: tuple[str, ...] = ()
    streaming_kind: str = "offline"
    server_arguments: tuple[str, ...] | None = None
    server_executable: Path | None = None
    server_accepts_language: bool = True
    environment_overrides: tuple[tuple[str, str], ...] = ()
    audio_family: str | None = None
    mode_executables: dict[str, Path] | None = None
    mode_environments: dict[str, tuple[tuple[str, str], ...]] | None = None
    session_options: dict[str, object] | None = None
    request_options: dict[str, object] | None = None
    streaming_request_options: dict[str, object] | None = None


def _weight(label: str) -> str:
    return str(model_cfg.path(label))


def _binary(component: str, relative: str, suffix: str | None = None) -> Path:
    """call sites spell the Windows name. The suffix follows this OS."""
    stem = relative[:-4] if relative.lower().endswith(".exe") else relative
    name = stem + (platform_api.EXECUTABLE_SUFFIX if suffix is None else suffix)
    return project_cfg.component(component).framework_dir / name


def _options(flag: str, values: dict[str, object]) -> tuple[str, ...]:
    """Render AudioCpp key/value CLI options from the same mapping the generated config uses."""

    def text(value: object) -> str:
        return str(value).lower() if isinstance(value, bool) else str(value)

    return tuple(part for key, value in values.items() for part in (flag, f"{key}={text(value)}"))


ASR_FILE_PROFILES = {
    "audiocpp-cohere2": FileAsrProfile(
        "speech/both/audiocpp",
        _binary("speech/both/audiocpp", "vulkan/audiocpp_cli.exe"),
        (
            "--task",
            "asr",
            "--family",
            "cohere_asr2",
            "--model",
            _weight("asr/cohere-transcribe-2.0-q8_0/cohere-transcribe-2.0-q8_0.gguf"),
            "--audio",
            "{input}",
            "--language",
            "{language}",
        ),
        ("asr/cohere-transcribe-2.0-q8_0/cohere-transcribe-2.0-q8_0.gguf",),
        {"offline": ()},
        server_arguments=("--config", "{config}", "--port", "{port}", "--no-ui"),
        server_executable=_binary("speech/both/audiocpp", "vulkan/audiocpp_server.exe"),
        audio_family="cohere_asr2",
    ),
    "nemo-speechcpp": FileAsrProfile(
        "speech/asr/nemo-speechcpp",
        _binary("speech/asr/nemo-speechcpp", "vulkan/bin/nemo-speech.exe"),
        (
            "transcribe",
            "{input}",
            "--model",
            _weight("asr/nemotron-3.5-q8_0/nemotron-3.5-q8_0.gguf"),
            "--backend",
            "vulkan",
            "--language",
            "{language}",
        ),
        ("asr/nemotron-3.5-q8_0/nemotron-3.5-q8_0.gguf",),
        {"offline": (), "streaming": ("--stream",), "live": ("--live",)},
        streaming_kind="cache-aware Nemotron; recorded chunks or microphone",
        server_arguments=("serve", "--asr-model", "{model}", "--backend", "vulkan", "--port", "{port}", "--no-ui"),
    ),
    "speechcpp": FileAsrProfile(
        "speech/asr/speechcpp",
        _binary("speech/asr/speechcpp", "vulkan/speech.exe"),
        (
            "asr",
            _weight("asr/qwen3-asr-0.6b-q8_0/Qwen3-ASR-0.6B-Q8_0.gguf"),
            "--device",
            "gpu",
            "--threads",
            "4",
            "--language",
            "{language}",
            "{input}",
        ),
        ("asr/qwen3-asr-0.6b-q8_0/Qwen3-ASR-0.6B-Q8_0.gguf", "asr/silero-vad/silero-vad-309K-v6.2-F32.gguf"),
        {"offline": (), "live": ("--vad", _weight("asr/silero-vad/silero-vad-309K-v6.2-F32.gguf"), "--live")},
        streaming_kind="VAD-delimited Qwen utterances; not a native streaming Qwen model",
        server_arguments=("serve", "{model}", "--device", "gpu", "--threads", "4", "--port", "{port}"),
    ),
}

ASR_FILE_PROFILES["audiocpp-vulkan"] = FileAsrProfile(
    "speech/both/audiocpp",
    _binary("speech/both/audiocpp", "vulkan/audiocpp_cli.exe"),
    (
        "--task",
        "asr",
        "--family",
        "nemotron_asr",
        "--model",
        _weight("asr/nemotron-3.5-q8_0/nemotron-3.5-asr-streaming-0.6b-q8_0.gguf"),
        "--backend",
        "vulkan",
        "--audio",
        "{input}",
        "--language",
        "{language}",
    ),
    ("asr/nemotron-3.5-q8_0/nemotron-3.5-asr-streaming-0.6b-q8_0.gguf",),
    {"offline": (), "streaming": ("--mode", "streaming")},
    streaming_kind="cache-aware Nemotron; recorded chunks; separate AudioCpp GGUF",
    server_arguments=("--config", "{config}", "--port", "{port}", "--no-ui"),
    server_executable=_binary("speech/both/audiocpp", "vulkan/audiocpp_server.exe"),
    audio_family="nemotron_asr",
)

QWEN3_SESSION: dict[str, object] = {
    "attention": "flash",
    "packed_projections": True,
    "kv_cache_type": "f16",
    "kv_cache_alignment": 256,
    "offline_batch_size": 2,
}
ASR_FILE_PROFILES["audiocpp-qwen3"] = FileAsrProfile(
    "speech/both/audiocpp",
    _binary("speech/both/audiocpp", "vulkan/audiocpp_cli.exe"),
    (
        "--task",
        "asr",
        "--family",
        "qwen3_asr",
        "--model",
        _weight("asr/qwen3-asr-1.7b-q8_0/qwen3-asr-1.7b-q8_0.gguf"),
        "--backend",
        "vulkan",
        "--audio",
        "{input}",
        "--language",
        "{language}",
        *_options("--session-option", QWEN3_SESSION),
    ),
    ("asr/qwen3-asr-1.7b-q8_0/qwen3-asr-1.7b-q8_0.gguf",),
    {"offline": (), "streaming": ("--mode", "streaming")},
    streaming_kind="native streaming Qwen3 checkpoint; separate AudioCpp GGUF from the llama.cpp file",
    server_arguments=("--config", "{config}", "--port", "{port}", "--no-ui"),
    server_executable=_binary("speech/both/audiocpp", "vulkan/audiocpp_server.exe"),
    audio_family="qwen3_asr",
    session_options=QWEN3_SESSION,
    streaming_request_options={"audio_chunk_duration_sec": 3},
)

for key, label, streaming, streaming_kind, accepts_language in (
    (
        "parakeetcpp-v3",
        "asr/parakeet-tdt-0.6b-v3-q8_0/tdt-0.6b-v3-q8_0.gguf",
        False,
        "offline multilingual Parakeet v3",
        False,
    ),
    (
        "parakeetcpp-fluid",
        "asr/fluid-speech-pro-q8_0/fluid-speech-pro-q8_0.gguf",
        False,
        "offline multilingual Fluid Speech Pro",
        False,
    ),
    (
        "parakeetcpp-nemotron-streaming",
        "asr/nemotron-3.5-streaming-q8_0/nemotron-3.5-asr-streaming-0.6b-q8_0.gguf",
        True,
        "cache-aware Nemotron",
        True,
    ),
):
    vad = ("--vad", "--vad-model", _weight("asr/silero-vad-f16/silero-vad-f16.gguf"))
    ASR_FILE_PROFILES[key] = FileAsrProfile(
        "speech/asr/parakeetcpp",
        _binary("speech/asr/parakeetcpp", "vulkan/parakeet-cli.exe"),
        (
            "transcribe",
            "--model",
            _weight(label),
            "--input",
            "{input}",
            "--threads",
            "4",
            *(("--lang", "{language}") if streaming else ()),
        ),
        (label, "asr/silero-vad-f16/silero-vad-f16.gguf"),
        {"offline": vad, **({"streaming": ("--stream",)} if streaming else {})},
        languages=() if streaming else ("auto",),
        streaming_kind=streaming_kind,
        server_arguments=("--model", "{model}", "--port", "{port}", "--threads", "4"),
        server_executable=_binary("speech/asr/parakeetcpp", "vulkan/parakeet-server.exe"),
        server_accepts_language=accepts_language,
        environment_overrides=(("PARAKEET_DEVICE", "gpu"),),
        mode_executables={"streaming": _binary("speech/asr/parakeetcpp", "cpu/parakeet-cli.exe")}
        if streaming
        else None,
        mode_environments={"streaming": (("PARAKEET_DEVICE", "cpu"),)} if streaming else None,
    )


def _profile_frameworks(usage: dict[str, set[str]]) -> None:
    for profile in ASR_FILE_PROFILES.values():
        framework = profile.component.rsplit("/", 1)[-1]
        for label in profile.models:
            usage.setdefault(label, set()).add(framework)


def _configured_frameworks(usage: dict[str, set[str]]) -> None:
    for framework, settings in (
        ("llamacpp", speech_cfg.QWEN3_ASR),
        ("llamacpp", speech_cfg.LLAMACPP_COHERE_ASR),
        ("whispercpp", speech_cfg.WHISPERCPP_ASR),
    ):
        for attribute in ("model", "mmproj"):
            path = getattr(settings, attribute, None)
            if not isinstance(path, Path):
                continue
            label = model_cfg.label_for_path(path)
            if label:
                usage.setdefault(label, set()).add(framework)


ASR_HELPER_FRAMEWORKS = {"asr/silero-vad/silero_vad_16k.safetensors": ("audiocpp",)}


def _helper_frameworks(usage: dict[str, set[str]]) -> None:
    for label, frameworks in ASR_HELPER_FRAMEWORKS.items():
        usage.setdefault(label, set()).update(frameworks)


def model_frameworks() -> dict[str, tuple[str, ...]]:
    """Canonical framework ids using each ASR catalog model, derived from the ASR profiles."""
    usage: dict[str, set[str]] = {}
    _profile_frameworks(usage)
    _configured_frameworks(usage)
    _helper_frameworks(usage)
    return {label: tuple(sorted(frameworks)) for label, frameworks in sorted(usage.items())}
