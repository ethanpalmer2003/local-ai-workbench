"""ComfyUI video and image generation for the speech workspace, over its HTTP API.

Nova3D SDXL components as ComfyUI lists them through
the sdxl extra_model_paths section
"""

import base64
import hashlib
import json
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from scripts.config import project_config as project_cfg
from scripts.config import speaker_profiles
from scripts.config.comfyui import minimax_h3, video_overlay
from scripts.config.comfyui.workflow_overrides import PLACEHOLDER_IMAGE, LTXWorkflowOverrides, patch_image, workflow
from scripts.config.models import api as model_cfg
from scripts.shared.image_formats import webp_bytes
from scripts.shared.io import atomic

DEFAULT_WORKFLOW = project_cfg.SCRIPTS_DIR / "config/comfyui/video_ltx2_5_i2v_default.json"
SUBMIT_TIMEOUT = 30
POLL_TIMEOUT = 900
NOVA_UNET = model_cfg.path(model_cfg.ModelId.IMAGE_NOVA3DCGXL_ILV90_Q4_K_GGUF.value).name
SDXL_CLIP_L = model_cfg.path(model_cfg.ModelId.IMAGE_NOVA3D_CLIP_L_SAFETENSORS.value).name
SDXL_CLIP_G = model_cfg.path(model_cfg.ModelId.IMAGE_NOVA3D_CLIP_G_SAFETENSORS.value).name
SDXL_VAE = model_cfg.path(model_cfg.ModelId.IMAGE_NOVA3D_XLVAEC_C91_SAFETENSORS.value).name
FLUX3_UNET = model_cfg.path("image/flux-3-image-klein-UD-Q4_K_XL.gguf").name
FLUX3_CLIP = model_cfg.path("image/Qwen3-VL-4B-Instruct-UD-Q4_K_XL.gguf").name
FLUX2_VAE = model_cfg.path("image/flux2-vae.safetensors").name
QWEN21_UNET = model_cfg.path("image/qwen-image-2.1-turbo-Q4_K_M.gguf").name
QWEN21_CLIP = model_cfg.path("image/Qwen3-VL-8B-Instruct-UD-Q4_K_XL.gguf").name
QWEN21_VAE = model_cfg.path("image/qwen_image_2.1_vae_bf16.safetensors").name


def _video_graph(request: dict[str, Any]) -> dict[str, Any]:
    """The saved LTX workflow as an API graph with the workspace request applied."""
    saved = json.loads(DEFAULT_WORKFLOW.read_text(encoding="utf-8"))
    patch_image(saved, video_overlay.image() or None)
    prompt = request.get("prompt") or video_overlay.prompt() or None
    overrides = LTXWorkflowOverrides(
        prompt=prompt, seconds=request.get("seconds"), fps=request.get("fps"), resolution=request.get("resolution")
    )
    graph = workflow(saved, overrides)
    seed = request.get("seed")
    if seed is not None:
        for node in graph.values():
            inputs = node.get("inputs") if isinstance(node, dict) else None
            if isinstance(inputs, dict) and "noise_seed" in inputs:
                inputs["noise_seed"] = int(seed)
    return graph


def _minimax_h3_video_graph(request: dict[str, Any]) -> dict[str, Any]:
    """The MiniMax H3 Pika turbo graph: first frame plus prompt, 24 fps video and audio."""
    return minimax_h3.build_graph(
        "turbo",
        image=request.get("image") or video_overlay.image() or PLACEHOLDER_IMAGE,
        prompt=request.get("prompt") or video_overlay.prompt() or "",
        width=int(request.get("width") or minimax_h3.DEFAULT_WIDTH),
        height=int(request.get("height") or minimax_h3.DEFAULT_HEIGHT),
        seed=int(request.get("seed") or minimax_h3.DEFAULT_SEED),
    )


def _size(request: dict[str, Any]) -> tuple[int, int]:
    return int(request.get("width") or 1024), int(request.get("height") or 1024)


def _loaders(unet_name: str, clip_node: dict[str, Any], vae_name: str) -> dict[str, Any]:
    return {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": unet_name}},
        "2": clip_node,
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": vae_name}},
    }


def _latent(class_type: str, request: dict[str, Any]) -> dict[str, Any]:
    width, height = _size(request)
    return {"class_type": class_type, "inputs": {"width": width, "height": height, "batch_size": 1}}


def _encode(text: str, clip_ref: list[str | int]) -> dict[str, Any]:
    return {"class_type": "CLIPTextEncode", "inputs": {"text": text, "clip": clip_ref}}


def _ksampler_inputs(
    request: dict[str, Any],
    model_ref: list[str | int],
    positive: list[str | int],
    negative: list[str | int],
    latent_id: str,
    *,
    steps: int,
    cfg: float,
    denoise: float = 1.0,
) -> dict[str, Any]:
    return {
        "model": model_ref,
        "positive": positive,
        "negative": negative,
        "latent_image": [latent_id, 0],
        "seed": int(request.get("seed") or minimax_h3.DEFAULT_SEED),
        "steps": int(request.get("steps") or steps),
        "cfg": float(request.get("cfg_scale") or request.get("cfg") or cfg),
        "sampler_name": request.get("sampler_name") or "euler",
        "scheduler": "normal",
        "denoise": denoise,
    }


def _finish(graph: dict[str, Any], samples_id: str, prefix: str) -> dict[str, Any]:
    graph["11"] = {"class_type": "VAEDecode", "inputs": {"samples": [samples_id, 0], "vae": ["3", 0]}}
    graph["12"] = {"class_type": "SaveImage", "inputs": {"images": ["11", 0], "filename_prefix": prefix}}
    return graph


def _strength(request: dict[str, Any]) -> float:
    value = request.get("strength")
    strength = 0.75 if value is None else float(value)
    if not 0.0 <= strength <= 1.0:
        raise ValueError("Strength must be between 0 and 1")
    return strength


def _init_image_ref(graph: dict[str, Any], request: dict[str, Any], width: int, height: int) -> list[str | int] | None:
    name = request.get("_init_image_name")
    if not isinstance(name, str) or not name:
        return None
    graph["20"] = {"class_type": "LoadImage", "inputs": {"image": name}}
    graph["21"] = {
        "class_type": "ImageScale",
        "inputs": {
            "image": ["20", 0],
            "upscale_method": "lanczos",
            "width": width,
            "height": height,
            "crop": "disabled",
        },
    }
    graph["22"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["21", 0], "vae": ["3", 0]}}
    return ["22", 0]


def _decode_init_image(value: object) -> tuple[bytes, str]:
    if not isinstance(value, str) or not value:
        raise ValueError("init_image must be a data URL")
    head, separator, body = value.partition(",")
    if not separator or not head.startswith("data:image/"):
        raise ValueError("init_image must be a data URL")
    mime = head[5:].split(";", 1)[0] or "image/png"
    try:
        raw = base64.b64decode(body, validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("init_image is not valid base64") from error
    if not raw:
        raise ValueError("init_image is empty")
    return raw, mime


def _upload_init_image(base: str, value: object) -> str:
    raw, mime = _decode_init_image(value)
    suffix = {"image/jpeg": ".jpg", "image/webp": ".webp"}.get(mime, ".png")
    filename = f"workbench-init-{hashlib.sha256(raw).hexdigest()[:12]}{suffix}"
    try:
        response = requests.post(
            base + "/upload/image",
            files={"image": (filename, raw, mime)},
            data={"overwrite": "true", "type": "input"},
            timeout=SUBMIT_TIMEOUT,
        )
    except requests.RequestException as error:
        raise RuntimeError(f"ComfyUI refused the input image: {error}") from error
    if response.status_code != 200:
        raise RuntimeError(f"ComfyUI refused the input image: {response.text[:200]}")
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("name"), str):
        raise RuntimeError("ComfyUI returned no uploaded image name")
    subfolder = payload.get("subfolder")
    return f"{subfolder}/{payload['name']}" if isinstance(subfolder, str) and subfolder else payload["name"]


def image_graph(request: dict[str, Any], *, lora_folder: Path | None = None) -> dict[str, Any]:
    """The Nova3D SDXL graph: GGUF unet with separately loaded clip and VAE safetensors."""
    graph: dict[str, Any] = _loaders(
        NOVA_UNET,
        {
            "class_type": "DualCLIPLoaderGGUF",
            "inputs": {"clip_name1": SDXL_CLIP_L, "clip_name2": SDXL_CLIP_G, "type": "sdxl"},
        },
        SDXL_VAE,
    )
    width, height = _size(request)
    init_ref = _init_image_ref(graph, request, width, height)
    model_ref = ["1", 0]
    clip_ref = ["2", 0]
    for index, row in enumerate(speaker_profiles.lora_rows(request.get("loras"), folder=lora_folder), start=100):
        node_id = str(index)
        graph[node_id] = {
            "class_type": "LoraLoader",
            "inputs": {
                "lora_name": row["file"],
                "strength_model": float(row["weight"]),
                "strength_clip": float(row["weight"]),
                "model": model_ref,
                "clip": clip_ref,
            },
        }
        model_ref, clip_ref = [node_id, 0], [node_id, 0]
    if init_ref is None:
        graph["9"] = _latent("EmptyLatentImage", request)
    graph["6"] = _encode(request.get("prompt") or "", clip_ref)
    graph["7"] = _encode(request.get("negative") or "", clip_ref)
    graph["10"] = {
        "class_type": "KSampler",
        "inputs": _ksampler_inputs(
            request,
            model_ref,
            ["6", 0],
            ["7", 0],
            "22" if init_ref else "9",
            steps=20,
            cfg=7.0,
            denoise=_strength(request) if init_ref else 1.0,
        ),
    }
    return _finish(graph, "10", "nova3d")


def _flux3_image_graph(request: dict[str, Any]) -> dict[str, Any]:
    """The FLUX 3 Klein distilled graph: GGUF unet, Qwen3-VL GGUF clip, Flux2Scheduler sigmas, no CFG."""
    width, height = _size(request)
    graph: dict[str, Any] = _loaders(
        FLUX3_UNET, {"class_type": "CLIPLoaderGGUF", "inputs": {"clip_name": FLUX3_CLIP, "type": "flux3"}}, FLUX2_VAE
    )
    graph["4"] = _encode(request.get("prompt") or "", ["2", 0])
    graph["6"] = {
        "class_type": "Flux2Scheduler",
        "inputs": {"steps": int(request.get("steps") or 16), "width": width, "height": height},
    }
    graph["7"] = {
        "class_type": "RandomNoise",
        "inputs": {"noise_seed": int(request.get("seed") or minimax_h3.DEFAULT_SEED)},
    }
    graph["8"] = {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": ["4", 0]}}
    graph["9"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}}
    init_ref = _init_image_ref(graph, request, width, height)
    if init_ref:
        graph["23"] = {
            "class_type": "SplitSigmasDenoise",
            "inputs": {"sigmas": ["6", 0], "denoise": _strength(request)},
        }
        graph["24"] = {
            "class_type": "AddNoise",
            "inputs": {"model": ["1", 0], "noise": ["7", 0], "sigmas": ["23", 1], "latent_image": init_ref},
        }
        latent_ref, sigmas_ref = ["24", 0], ["23", 1]
    else:
        graph["5"] = _latent("EmptyFlux2LatentImage", request)
        latent_ref, sigmas_ref = ["5", 0], ["6", 0]
    graph["10"] = {
        "class_type": "SamplerCustomAdvanced",
        "inputs": {
            "noise": ["7", 0],
            "guider": ["8", 0],
            "sampler": ["9", 0],
            "sigmas": sigmas_ref,
            "latent_image": latent_ref,
        },
    }
    return _finish(graph, "10", "flux3klein")


def _qwen21_image_graph(request: dict[str, Any]) -> dict[str, Any]:
    """The Qwen-Image-2.1 Turbo graph: GGUF unet, Qwen3-VL GGUF clip, 8 steps at guidance 1."""
    graph: dict[str, Any] = _loaders(
        QWEN21_UNET,
        {"class_type": "CLIPLoaderGGUF", "inputs": {"clip_name": QWEN21_CLIP, "type": "qwen_image"}},
        QWEN21_VAE,
    )
    graph["4"] = _encode(request.get("prompt") or "", ["2", 0])
    graph["5"] = _encode(request.get("negative") or "", ["2", 0])
    width, height = _size(request)
    init_ref = _init_image_ref(graph, request, width, height)
    if init_ref is None:
        graph["9"] = _latent("EmptyLatentImage", request)
    graph["10"] = {
        "class_type": "KSampler",
        "inputs": _ksampler_inputs(
            request,
            ["1", 0],
            ["4", 0],
            ["5", 0],
            "22" if init_ref else "9",
            steps=8,
            cfg=1.0,
            denoise=_strength(request) if init_ref else 1.0,
        ),
    }
    return _finish(graph, "10", "qwen21")


def submit(base: str, graph: dict[str, Any]) -> str:
    try:
        response = requests.post(
            base + "/prompt", json={"prompt": graph, "client_id": uuid.uuid4().hex}, timeout=SUBMIT_TIMEOUT
        )
    except requests.RequestException as error:
        raise RuntimeError(f"ComfyUI refused the prompt submission: {error}") from error
    submitted = response.json()
    if not isinstance(submitted, dict):
        raise ValueError("Expected a JSON object")
    if response.status_code != 200:
        raise RuntimeError(f"ComfyUI rejected the workflow: {submitted}")
    return str(submitted["prompt_id"])


def wait(
    base: str,
    prompt_id: str,
    *,
    fetcher: Callable[..., Any] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    fetch_history = requests.get if fetcher is None else fetcher
    sleep = time.sleep if sleeper is None else sleeper
    deadline = time.monotonic() + POLL_TIMEOUT
    while time.monotonic() < deadline:
        try:
            history = fetch_history(base + "/history/" + prompt_id, timeout=SUBMIT_TIMEOUT).json()
        except requests.RequestException as error:
            raise RuntimeError(f"ComfyUI stopped answering while polling prompt {prompt_id}: {error}") from error
        if not isinstance(history, dict):
            raise RuntimeError("ComfyUI history response is not a JSON object")
        entry = history.get(prompt_id)
        if entry:
            status = entry.get("status", {})
            if status.get("status_str") == "success":
                return entry
            if status.get("status_str") == "error":
                messages = [str(m.get("exception_message", m)) for m in status.get("messages", [])]
                raise RuntimeError(f"ComfyUI execution failed: {'; '.join(messages) or entry}")
        sleep(2)
    raise TimeoutError("ComfyUI generation exceeded 900 seconds")


def output_file(entry: dict[str, Any], kind: str) -> dict[str, Any]:
    """SaveVideo reports its file under the images key with video metadata, not a videogen key."""
    keys = (kind, "images") if kind == "videogen" else (kind,)
    for node in entry.get("outputs", {}).values():
        for key in keys:
            for item in node.get(key, []):
                if kind == "videogen" and not str(item.get("filename", "")).lower().endswith((".mp4", ".webm", ".mov")):
                    continue
                return item
    raise RuntimeError(f"ComfyUI produced no {kind} output: {entry}")


def fetch(base: str, item: dict[str, Any]) -> bytes:
    response = requests.get(
        base + "/view",
        params={
            "filename": item["filename"],
            "subfolder": item.get("subfolder", ""),
            "type": item.get("type", "output"),
        },
        timeout=120,
    )
    response.raise_for_status()
    return response.content


def generate(
    base: str,
    request: dict[str, Any],
    output_dir: Path,
    *,
    submit_fn: Callable[..., str] | None = None,
    wait_fn: Callable[..., dict[str, Any]] | None = None,
    output_fn: Callable[..., dict[str, Any]] | None = None,
    fetch_fn: Callable[..., bytes] | None = None,
) -> dict[str, Any]:
    """Generate one video or image through ComfyUI, save the output, and describe it."""
    backend = request.get("backend")
    if backend in {"comfyui-image", "comfyui-flux3", "comfyui-qwen21"}:
        graphs = {
            "comfyui-image": (image_graph, "nova3d"),
            "comfyui-flux3": (_flux3_image_graph, "flux3klein/distilled"),
            "comfyui-qwen21": (_qwen21_image_graph, "qwen21/turbo"),
        }
        builder, model_key = graphs[str(backend)]
        prepared = dict(request)
        if prepared.get("init_image"):
            prepared["_init_image_name"] = _upload_init_image(base, prepared["init_image"])
        graph, kind, key = builder(prepared), "images", "image"
        folder = output_dir / "images" / model_key
    elif backend == "comfyui-video":
        graph, kind, key = _video_graph(request), "videogen", "videogen"
        folder = output_dir / "videogen" / "comfyui"
    elif backend == "comfyui-minimax-h3":
        graph, kind, key = _minimax_h3_video_graph(request), "videogen", "videogen"
        folder = output_dir / "videogen" / "minimax-h3"
    else:
        raise ValueError("Choose a ComfyUI backend")
    submit_prompt = submit if submit_fn is None else submit_fn
    wait_for = wait if wait_fn is None else wait_fn
    pick_output = output_file if output_fn is None else output_fn
    download = fetch if fetch_fn is None else fetch_fn
    prompt_id = submit_prompt(base, graph)
    entry = wait_for(base, prompt_id)
    item = pick_output(entry, kind)
    raw = download(base, item)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    if kind == "images":
        raw = webp_bytes(raw)
        suffix, mime = ".webp", "image/webp"
    else:
        suffix, mime = Path(str(item["filename"])).suffix or ".mp4", "video/mp4"
    saved = folder / f"comfyui_{stamp}{suffix}"
    atomic.write_bytes(saved, raw)
    return {key: {"filename": saved.name, "b64": base64.b64encode(raw).decode(), "mime": mime}, "saved": saved.name}
