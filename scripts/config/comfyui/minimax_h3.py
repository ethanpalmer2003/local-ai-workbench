"""MiniMax H3 Pika video graph: one owner for the benchmark and workspace generation."""

from typing import Any

from scripts.config.launcher_profiles import DEFAULT_SEED

CASES = ("turbo", "flex")
UNET = "minimax_h3_fl2va_pruned-Q4_K.gguf"
ENCODER = "qwen3vl-32B-MiniMax-H3-Q4_K_M.gguf"
VIDEO_VAE = "minimax_h3_video_vae_int8_convrot.safetensors"
AUDIO_VAE = "minimax_h3_audio_vae_fp32.safetensors"
LORAS = {"turbo": "pika_h3_flex_turbo_4step_fl2va.safetensors", "flex": "pika_h3_flex_fl2va_v1_bf16.safetensors"}
FLEX_SIGMAS = "1.0, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0.0"
DEFAULT_WIDTH = 416
DEFAULT_HEIGHT = 544
DEFAULT_LENGTH = 243
DEFAULT_PREFIX = "video/minimax-h3"


def build_graph(
    case: str,
    *,
    image: str,
    prompt: str,
    prefix: str = DEFAULT_PREFIX,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    length: int = DEFAULT_LENGTH,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Build one MiniMax H3 Pika adapter workflow for the selected sampler case."""
    if case not in CASES:
        raise ValueError(f"Unknown MiniMax H3 case: {case}")
    sampler = "euler" if case == "turbo" else "lcm"
    graph: dict[str, Any] = {
        "1": {"class_type": "LoadImage", "inputs": {"image": image}},
        "2": {"class_type": "UnetLoaderGGUFDynamicVRAM", "inputs": {"unet_name": UNET}},
        "3": {"class_type": "CLIPLoaderGGUFDynamicVRAM", "inputs": {"clip_name": ENCODER, "type": "minimax"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": VIDEO_VAE}},
        "5": {"class_type": "VAELoader", "inputs": {"vae_name": AUDIO_VAE}},
        "6": {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"model": ["2", 0], "lora_name": LORAS[case], "strength_model": 1.0},
        },
        "8": {
            "class_type": "MiniMaxH3ImageToVideo",
            "inputs": {
                "clip": ["3", 0],
                "vae": ["4", 0],
                "prompt": prompt,
                "width": width,
                "height": height,
                "length": length,
                "first_frame": ["1", 0],
            },
        },
        "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "10": {"class_type": "BasicGuider", "inputs": {"model": ["7", 0], "conditioning": ["8", 0]}},
        "11": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": sampler}},
        "13": {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {
                "noise": ["9", 0],
                "guider": ["10", 0],
                "sampler": ["11", 0],
                "sigmas": ["12", 0],
                "latent_image": ["8", 1],
            },
        },
        "14": {"class_type": "VAEDecode", "inputs": {"samples": ["13", 0], "vae": ["4", 0]}},
        "15": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["13", 0], "vae": ["5", 0]}},
        "16": {
            "class_type": "CreateVideo",
            "inputs": {
                "images": ["14", 0],
                "audio": ["15", 0],
                "fps": 24.0,
                "bit_depth": 8,
                "color_space": "sRGB",
                "codec": "none",
            },
        },
        "17": {
            "class_type": "SaveVideo",
            "inputs": {
                "video": ["16", 0],
                "filename_prefix": prefix,
                "format": "auto",
                "format.codec": "auto",
                "codec": "auto",
            },
        },
    }
    if case == "turbo":
        graph["7"] = {
            "class_type": "MiniMaxH3SigmaShift",
            "inputs": {"model": ["6", 0], "shift_video": 6.0, "shift_audio": 3.0},
        }
        graph["12"] = {
            "class_type": "BasicScheduler",
            "inputs": {"model": ["7", 0], "scheduler": "simple", "steps": 4, "denoise": 1.0},
        }
    else:
        graph["7"] = {
            "class_type": "MiniMaxH3SigmaShift",
            "inputs": {"model": ["6", 0], "shift_video": 12.0, "shift_audio": 3.0},
        }
        graph["12"] = {"class_type": "ManualSigmas", "inputs": {"sigmas": FLEX_SIGMAS}}
    return graph
