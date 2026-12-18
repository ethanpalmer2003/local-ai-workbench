"""Catalog entries that form one multi-file model package."""

from dataclasses import dataclass

CPU_ONLY_MODELS = frozenset({"audiocpp/silero-vad", "asr/speechcpp/silero-vad", "asr/parakeetcpp/silero-vad-f16"})
MODIFIER_PREFIXES = ("lora/",)


@dataclass(frozen=True)
class ModelPackage:
    id: str
    category: str
    members: tuple[str, ...]
    vram_ignore: tuple[str, ...] = ()
    vram_phases: tuple[tuple[str, ...], ...] = ()
    vram_cpu_moe: tuple[tuple[str, int], ...] = ()
    notes: str = ""
    primary: bool = True


PACKAGES: tuple[ModelPackage, ...] = (
    ModelPackage(
        "comfyui/ltx-2.5",
        "video",
        (
            "comfyui/ltx-2.5-22b-distilled-UD-Q3_K_XL",
            "comfyui/gemma4-12b-with-proj-ltx-2.5-Q4_K_M",
            "comfyui/ltx-2.5-audio-vae-bf16-unsloth",
            "comfyui/ltx-2.5-video-vae-bf16",
            "comfyui/ltx-2.5-video-vae-conv-bf16-unsloth",
            "comfyui/ltx-2.5-upscaler-x2-unsloth",
        ),
        vram_ignore=("comfyui/ltx-2.5-video-vae-conv-bf16-unsloth",),
        vram_phases=(
            ("comfyui/gemma4-12b-with-proj-ltx-2.5-Q4_K_M",),
            (
                "comfyui/ltx-2.5-22b-distilled-UD-Q3_K_XL",
                "comfyui/ltx-2.5-audio-vae-bf16-unsloth",
                "comfyui/ltx-2.5-video-vae-bf16",
                "comfyui/ltx-2.5-upscaler-x2-unsloth",
            ),
        ),
        notes="Peak estimate: max(text encoder, diffusion/decode); conv VAE alternate not counted.",
    ),
    ModelPackage(
        "sdcpp/nova3d-xl",
        "image",
        ("sdcpp/nova3DCGXL_ilV90_q4_K", "sdcpp/clip_g", "sdcpp/clip_l", "sdcpp/xlVAEC_c91"),
        vram_ignore=("sdcpp/clip_g", "sdcpp/clip_l", "sdcpp/xlVAEC_c91"),
        notes="sd.cpp loads bundled CLIP and VAE inside the GGUF.",
    ),
    ModelPackage(
        "comfyui/nova3d-xl",
        "image",
        ("sdcpp/nova3DCGXL_ilV90_q4_K", "sdcpp/clip_g", "sdcpp/clip_l", "sdcpp/xlVAEC_c91"),
        notes="ComfyUI loads the GGUF unet plus separate CLIP and VAE files.",
        primary=False,
    ),
    ModelPackage(
        "llamacpp/gemma-4-E4B",
        "llm-multilingual",
        ("llamacpp/gemma-4-E4B-it-IQ4_XS", "llamacpp/unsloth_gemma-4-E4B-it-mmproj-BF16"),
    ),
    ModelPackage(
        "strata/Qwen4-35B-A3B",
        "llm-coding",
        ("strata/Qwen4-35B-A3B-UD-IQ4_XS", "strata/Qwen4-35B-A3B-UD-Q8_K_XL-PLE"),
        vram_ignore=("strata/Qwen4-35B-A3B-UD-Q8_K_XL-PLE",),
        vram_cpu_moe=(("strata/Qwen4-35B-A3B-UD-IQ4_XS", 20),),
        notes="Default repo settings: 128K context, int8/q8_0 KV, n-cpu-moe 20. PLE stays on CPU/SSD.",
    ),
    ModelPackage(
        "strata/Swift-Qwen4-35B-A3B",
        "llm-coding",
        ("strata/Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_S", "strata/Qwen4-35B-A3B-UD-Q8_K_XL-PLE"),
        vram_ignore=("strata/Qwen4-35B-A3B-UD-Q8_K_XL-PLE",),
        vram_cpu_moe=(("strata/Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_S", 20),),
        notes="Default repo settings: 128K context, int8/q8_0 KV, n-cpu-moe 20. PLE stays on CPU/SSD.",
    ),
    ModelPackage(
        "asr/llamacpp/qwen3-asr-1.7b",
        "asr",
        ("asr/llamacpp/qwen3-asr-1.7b-q8_0", "asr/llamacpp/qwen3-asr-1.7b-mmproj-q8_0"),
    ),
    ModelPackage(
        "asr/speechcpp/qwen3-asr-0.6b", "asr", ("asr/speechcpp/qwen3-asr-0.6b-q8_0", "asr/speechcpp/silero-vad")
    ),
    ModelPackage(
        "asr/parakeetcpp/parakeet-tdt-0.6b-v3",
        "asr",
        ("asr/parakeetcpp/parakeet-tdt-0.6b-v3-q8_0", "asr/parakeetcpp/silero-vad-f16"),
    ),
    ModelPackage(
        "asr/parakeetcpp/nemotron-3.5-streaming",
        "asr",
        ("asr/parakeetcpp/nemotron-3.5-streaming-q8_0", "asr/parakeetcpp/silero-vad-f16"),
    ),
)


def package_for_member(label: str) -> str | None:
    """Primary package id when a catalog label belongs to exactly one primary package."""
    matches = {package.id for package in PACKAGES if package.primary and label in package.members}
    return next(iter(matches)) if len(matches) == 1 else None
