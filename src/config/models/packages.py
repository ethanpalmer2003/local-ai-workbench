"""Catalog entries that form one multi-file model package."""

import ast
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from src.config.models import api as models_api

CPU_ONLY_MODELS = frozenset(
    {
        "asr/silero-vad/silero_vad_16k.safetensors",
        "asr/silero-vad/silero-vad-309K-v6.2-F32.gguf",
        "asr/silero-vad-f16/silero-vad-f16.gguf",
    }
)
MODIFIER_PREFIXES = ("lora/",)
AUXILIARY_TOKENS = frozenset({"mmproj", "projector", "vad", "tokenizer", "vae", "upscaler", "ple"})
TEXT_ENCODER_TOKENS = frozenset({"clip", "gemma4", "te"})
TEXT_ENCODER_PREFIXES = ("qwen3",)
MEDIA_CATEGORIES = frozenset({"image", "videogen"})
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
            "videogen/unet/ltx-2.5-22b-distilled-UD-Q4_K_XL.gguf",
            "videogen/clip/gemma4-12b-with-proj-ltx-2.5-Q5_K_M.gguf",
            "videogen/vae/ltx-2.5-audio-vae-bf16-unsloth.safetensors",
            "videogen/vae/ltx-2.5-video-vae-bf16.safetensors",
            "videogen/vae/ltx-2.5-video-vae-conv-bf16-unsloth.safetensors",
            "videogen/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0-unsloth.safetensors",
        ),
        vram_ignore=("videogen/vae/ltx-2.5-video-vae-conv-bf16-unsloth.safetensors",),
        vram_phases=(
            ("videogen/clip/gemma4-12b-with-proj-ltx-2.5-Q5_K_M.gguf",),
            (
                "videogen/unet/ltx-2.5-22b-distilled-UD-Q4_K_XL.gguf",
                "videogen/vae/ltx-2.5-audio-vae-bf16-unsloth.safetensors",
                "videogen/vae/ltx-2.5-video-vae-bf16.safetensors",
                "videogen/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0-unsloth.safetensors",
            ),
        ),
    ),
    ModelPackage(
        "image/nova3d-xl",
        "image",
        (
            "image/nova3DCGXL_ilV90_q4_K.gguf",
            "image/nova3d/clip_g.safetensors",
            "image/nova3d/clip_l.safetensors",
            "image/nova3d/xlVAEC_c91.safetensors",
        ),
    ),
    ModelPackage(
        "image/flux3-klein",
        "image",
        (
            "image/flux-3-image-klein-UD-Q4_K_XL.gguf",
            "image/Qwen3-VL-4B-Instruct-UD-Q4_K_XL.gguf",
            "image/flux2-vae.safetensors",
        ),
    ),
    ModelPackage(
        "image/qwen-image-2-1",
        "image",
        (
            "image/qwen-image-2.1-turbo-Q4_K_M.gguf",
            "image/Qwen3-VL-8B-Instruct-UD-Q4_K_XL.gguf",
            "image/mmproj-qwen3vl-8b-it-q8_0.gguf",
            "image/qwen_image_2.1_vae_bf16.safetensors",
        ),
    ),
    ModelPackage(
        "image/krea-2-turbo",
        "image",
        (
            "image/unet/Krea-2-Turbo-Q4_K_M.gguf",
            "image/Qwen3-VL-4B-Instruct-UD-Q4_K_XL.gguf",
            "image/wan_2.1_vae.safetensors",
        ),
    ),
    ModelPackage(
        "image/kromoss",
        "image",
        (
            "image/unet/kromoss-Q4_K_M.gguf",
            "image/Qwen3.5-9B-Q4_K_M.gguf",
            "image/vae/flux2-vae_small.safetensors",
            "image/tokenizers/tokenizer_qwen3.5.json",
        ),
    ),
    ModelPackage(
        "image/ming-image-0.2-design",
        "image",
        (
            "image/unet/Ming-Image-0.2-Design-Q4_K_M.gguf",
            "image/Ming-Image-0.2-Design-TE-Q4_K_M.gguf",
            "image/ming_image_vae_bf16.safetensors",
            "image/tokenizers/ming_image_tokenizer.json",
        ),
    ),
    ModelPackage(
        "image/z-image-turbo",
        "image",
        (
            "image/unet/z-image-turbo-Q4_K_M.gguf",
            "image/Qwen3-4B-Instruct-2507-UD-Q4_K_XL.gguf",
            "image/z_image_ae.safetensors",
        ),
    ),
    ModelPackage(
        "image/anima-turbo",
        "image",
        (
            "image/unet/anima-turbo-v1.2b-Q4_K_M.gguf",
            "image/Qwen3-0.6B-Base-Q4_K_M.gguf",
            "image/qwen_image_vae.safetensors",
        ),
    ),
    ModelPackage(
        "llm/multilingual_models/gemma-4-E4B",
        "llm-multilingual",
        ("llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf", "llm/multilingual_models/mmproj-BF16.gguf"),
    ),
    ModelPackage(
        "llm/coding_models/Qwen4-35B-A3B",
        "llm-coding",
        ("llm/coding_models/Qwen4-35B-A3B-UD-IQ4_XS.gguf", "llm/coding_models/Qwen4-35B-A3B-Q8_K_XL-PLE.gguf"),
        vram_ignore=("llm/coding_models/Qwen4-35B-A3B-Q8_K_XL-PLE.gguf",),
        vram_cpu_moe=(("llm/coding_models/Qwen4-35B-A3B-UD-IQ4_XS.gguf", 20),),
    ),
    ModelPackage(
        "asr/qwen3-asr-1.7b-q8_0",
        "asr",
        (
            "asr/qwen3-asr-1.7b-q8_0/qwen3-asr-1.7b-q8_0-main.gguf",
            "asr/qwen3-asr-1.7b-mmproj-q8_0/mmproj-Qwen3-ASR-1.7B-Q8_0.gguf",
        ),
    ),
    ModelPackage(
        "asr/qwen3-asr-0.6b-q8_0",
        "asr",
        ("asr/qwen3-asr-0.6b-q8_0/Qwen3-ASR-0.6B-Q8_0.gguf", "asr/silero-vad/silero-vad-309K-v6.2-F32.gguf"),
    ),
    ModelPackage(
        "asr/parakeet-tdt-0.6b-v3-q8_0",
        "asr",
        ("asr/parakeet-tdt-0.6b-v3-q8_0/tdt-0.6b-v3-q8_0.gguf", "asr/silero-vad-f16/silero-vad-f16.gguf"),
    ),
    ModelPackage(
        "asr/fluid-speech-pro-q8_0",
        "asr",
        ("asr/fluid-speech-pro-q8_0/fluid-speech-pro-q8_0.gguf", "asr/silero-vad-f16/silero-vad-f16.gguf"),
    ),
    ModelPackage(
        "asr/nemotron-3.5-streaming-q8_0",
        "asr",
        (
            "asr/nemotron-3.5-streaming-q8_0/nemotron-3.5-asr-streaming-0.6b-q8_0.gguf",
            "asr/silero-vad-f16/silero-vad-f16.gguf",
        ),
    ),
)


def _member_tokens(label: str) -> set[str]:
    return set(TOKEN_SPLIT.split(label.casefold()))


def _auxiliary_member(label: str) -> bool:
    return bool(AUXILIARY_TOKENS & _member_tokens(label))


def is_media_package(package: ModelPackage) -> bool:
    """An image or video model combines at least two primary components, not a model and sidecars."""
    if package.category not in MEDIA_CATEGORIES:
        return False
    return sum(not _auxiliary_member(label) for label in package.members) >= 2


def media_member_group(label: str) -> str:
    """Which media estimate a package member belongs to: text_encoder or diffusion."""
    tokens = _member_tokens(label)
    if tokens & {"mmproj", "projector", "tokenizer"}:
        return "text_encoder"
    if tokens & {"vae", "upscaler"}:
        return "diffusion"
    if tokens & TEXT_ENCODER_TOKENS or any(token.startswith(TEXT_ENCODER_PREFIXES) for token in tokens):
        return "text_encoder"
    return "diffusion"


def package_for_member(label: str) -> str | None:
    """Package id when a catalog label belongs to exactly one package."""
    matches = {package.id for package in PACKAGES if label in package.members}
    return next(iter(matches)) if len(matches) == 1 else None


def _package_issues(package: ModelPackage, labels: set[str]) -> list[str]:
    issues: list[str] = []
    if not package.members:
        issues.append(f"package has no members: {package.id}")
    issues.extend(f"{package.id} names unknown model: {member}" for member in package.members if member not in labels)
    references = [
        *package.vram_ignore,
        *(label for phase in package.vram_phases for label in phase),
        *(label for label, _count in package.vram_cpu_moe),
    ]
    issues.extend(
        f"{package.id} references a model outside its members: {label}"
        for label in references
        if label not in package.members
    )
    return issues


def validate_packages(models: Iterable[Any] | None = None) -> None:
    """Refuse package metadata that names a missing model or a reference outside its package."""
    entries = models_api.MODELS if models is None else models
    labels = {str(model.label) for model in entries}
    issues: list[str] = []
    seen: set[str] = set()
    for package in PACKAGES:
        if package.id in seen:
            issues.append(f"duplicate package id: {package.id}")
        seen.add(package.id)
        issues.extend(_package_issues(package, labels))
    issues.extend(
        f"CPU_ONLY_MODELS names unknown model: {label}" for label in sorted(CPU_ONLY_MODELS) if label not in labels
    )
    if issues:
        raise ValueError("; ".join(sorted(set(issues))))


def _package_prune_block(node: ast.Call, label: str, lines: list[str]) -> tuple[str, str] | None:
    if getattr(node.func, "id", None) != "ModelPackage" or len(node.args) < 3:
        return None
    strings = {item.value for item in ast.walk(node) if isinstance(item, ast.Constant) and isinstance(item.value, str)}
    if label not in strings:
        return None
    try:
        members = tuple(ast.literal_eval(node.args[2]))
    except (ValueError, SyntaxError):
        return None
    if label not in members:
        return None
    remaining = tuple(member for member in members if member != label)
    if not remaining or not _auxiliary_member(label):
        return ("remove", "")
    block = "".join(lines[node.lineno - 1 : node.end_lineno])
    cleaned = re.sub(rf"""["']{re.escape(label)}["']\s*,?[ \t]*""", "", block)
    return ("replace", cleaned)


def prune_package_source(text: str, label: str) -> tuple[str, list[str]]:
    """Remove a retired model from package metadata.

    A primary member retires its package. a sidecar member is removed from the package. The source is
    parsed again before it is returned, so a malformed edit becomes a blocker instead of a broken file.
    """
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)
    removals: list[tuple[int, int]] = []
    replacements: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        action = _package_prune_block(node, label, lines)
        if action is None:
            continue
        kind, cleaned = action
        end = node.end_lineno if node.end_lineno is not None else node.lineno
        if kind == "remove":
            removals.append((node.lineno, end))
        else:
            replacements.append((node.lineno, end, cleaned))
    for start, end in sorted(removals, reverse=True):
        lines[start - 1 : end] = []
    for start, end, cleaned in sorted(replacements, reverse=True):
        lines[start - 1 : end] = [cleaned]
    updated = "".join(lines)
    try:
        ast.parse(updated)
    except SyntaxError as error:
        return text, [f"packages.py: pruning {label} left invalid syntax: {error.msg}"]
    return updated, []
