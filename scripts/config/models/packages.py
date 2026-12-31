"""Catalog entries that form one multi-file model package."""

import re
from dataclasses import dataclass

CPU_ONLY_MODELS = frozenset(
    {"speech/asr/audiocpp/silero-vad", "speech/asr/speechcpp/silero-vad", "speech/asr/parakeetcpp/silero-vad-f16"}
)
MODIFIER_PREFIXES = ("lora/",)
AUXILIARY_TOKENS = frozenset({"mmproj", "projector", "vad", "tokenizer", "vae", "upscaler", "ple"})
TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class ModelPackage:
    id: str
    category: str
    members: tuple[str, ...]
    vram_ignore: tuple[str, ...] = ()
    vram_phases: tuple[tuple[str, ...], ...] = ()
    vram_cpu_moe: tuple[tuple[str, int], ...] = ()
    notes: str = ""


PACKAGES: tuple[ModelPackage, ...] = (
    ModelPackage(
        "videogen/ltx-2.5",
        "videogen",
        (
            "videogen/ltx-2.5-22b-distilled-UD-Q4_K_XL",
            "videogen/gemma4-12b-with-proj-ltx-2.5-Q5_K_M",
            "videogen/ltx-2.5-audio-vae-bf16-unsloth",
            "videogen/ltx-2.5-video-vae-bf16",
            "videogen/ltx-2.5-video-vae-conv-bf16-unsloth",
            "videogen/ltx-2.5-upscaler-x2-unsloth",
        ),
        vram_ignore=("videogen/ltx-2.5-video-vae-conv-bf16-unsloth",),
        vram_phases=(
            ("videogen/gemma4-12b-with-proj-ltx-2.5-Q5_K_M",),
            (
                "videogen/ltx-2.5-22b-distilled-UD-Q4_K_XL",
                "videogen/ltx-2.5-audio-vae-bf16-unsloth",
                "videogen/ltx-2.5-video-vae-bf16",
                "videogen/ltx-2.5-upscaler-x2-unsloth",
            ),
        ),
    ),
    ModelPackage(
        "imagegen/nova3d-xl",
        "image",
        ("imagegen/nova3DCGXL_ilV90_q4_K", "imagegen/clip_g", "imagegen/clip_l", "imagegen/xlVAEC_c91"),
    ),
    ModelPackage(
        "imagegen/flux3-klein",
        "image",
        ("imagegen/flux-3-image-klein-UD-Q4_K_XL", "imagegen/qwen3vl-4b-UD-Q4_K_XL", "imagegen/flux2-vae"),
    ),
    ModelPackage(
        "imagegen/qwen-image-2-1",
        "image",
        (
            "imagegen/qwen-image-2.1-turbo-Q4_K_M",
            "imagegen/qwen3vl-8b-UD-Q4_K_XL",
            "imagegen/qwen3vl-8b-mmproj-q8_0",
            "imagegen/qwen-image-2.1-vae",
        ),
    ),
    ModelPackage(
        "imagegen/krea-2-turbo",
        "image",
        ("imagegen/krea-2-turbo-q4-k-m", "imagegen/qwen3vl-4b-UD-Q4_K_XL", "imagegen/wan-2-1-vae"),
    ),
    ModelPackage(
        "imagegen/kromoss",
        "image",
        (
            "imagegen/kromoss-q4-k-m",
            "imagegen/qwen3-5-9b-q4-k-m",
            "imagegen/flux2-vae-small",
            "imagegen/moss-tokenizer-qwen3-5",
        ),
    ),
    ModelPackage(
        "imagegen/ming-image-0.2-design",
        "image",
        (
            "imagegen/ming-image-0.2-design-Q4_K_M",
            "imagegen/ming-image-0.2-design-te-Q4_K_M",
            "imagegen/ming-image-vae",
            "imagegen/ming-image-tokenizer",
        ),
    ),
    ModelPackage(
        "imagegen/z-image-turbo",
        "image",
        ("imagegen/z-image-turbo-Q4_K_M", "imagegen/qwen3-4b-instruct-2507-UD-Q4_K_XL", "imagegen/z-image-vae"),
    ),
    ModelPackage(
        "imagegen/anima-turbo",
        "image",
        ("imagegen/anima-turbo-v1.2b-Q4_K_M", "imagegen/qwen3-06b-base-Q4_K_M", "imagegen/qwen-image-vae"),
    ),
    ModelPackage(
        "llamacpp/gemma-4-E4B",
        "llm-multilingual",
        ("llamacpp/gemma-4-E4B-it-IQ4_XS", "llamacpp/unsloth_gemma-4-E4B-it-mmproj-BF16"),
    ),
    ModelPackage(
        "llamacpp/Qwen4-35B-A3B",
        "llm-coding",
        ("llamacpp/Qwen4-35B-A3B-UD-IQ4_XS", "llamacpp/Qwen4-35B-A3B-Q8_K_XL-PLE"),
        vram_ignore=("llamacpp/Qwen4-35B-A3B-Q8_K_XL-PLE",),
        vram_cpu_moe=(("llamacpp/Qwen4-35B-A3B-UD-IQ4_XS", 20),),
    ),
    ModelPackage(
        "speech/asr/llamacpp/qwen3-asr-1.7b",
        "asr",
        ("speech/asr/llamacpp/qwen3-asr-1.7b-q8_0", "speech/asr/llamacpp/qwen3-asr-1.7b-mmproj-q8_0"),
    ),
    ModelPackage(
        "speech/asr/speechcpp/qwen3-asr-0.6b",
        "asr",
        ("speech/asr/speechcpp/qwen3-asr-0.6b-q8_0", "speech/asr/speechcpp/silero-vad"),
    ),
    ModelPackage(
        "speech/asr/parakeetcpp/parakeet-tdt-0.6b-v3",
        "asr",
        ("speech/asr/parakeetcpp/parakeet-tdt-0.6b-v3-q8_0", "speech/asr/parakeetcpp/silero-vad-f16"),
    ),
    ModelPackage(
        "speech/asr/parakeetcpp/fluid-speech-pro",
        "asr",
        ("speech/asr/parakeetcpp/fluid-speech-pro-q8_0", "speech/asr/parakeetcpp/silero-vad-f16"),
    ),
    ModelPackage(
        "speech/asr/parakeetcpp/nemotron-3.5-streaming",
        "asr",
        ("speech/asr/parakeetcpp/nemotron-3.5-streaming-q8_0", "speech/asr/parakeetcpp/silero-vad-f16"),
    ),
)


def _auxiliary_member(label: str) -> bool:
    return bool(AUXILIARY_TOKENS & set(TOKEN_SPLIT.split(label.casefold())))


def is_merged_package(package: ModelPackage) -> bool:
    """A merged model combines at least two primary component files, not a model and its sidecars."""
    return sum(not _auxiliary_member(label) for label in package.members) >= 2


def package_for_member(label: str) -> str | None:
    """Package id when a catalog label belongs to exactly one package."""
    matches = {package.id for package in PACKAGES if label in package.members}
    return next(iter(matches)) if len(matches) == 1 else None
