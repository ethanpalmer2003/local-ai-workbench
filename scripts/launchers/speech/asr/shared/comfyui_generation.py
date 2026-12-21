"""ComfyUI video and image generation for the speech workspace, over its HTTP API.

Nova3D SDXL components as ComfyUI lists them through
the sdxl extra_model_paths section
"""

import base64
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
from scripts.config.comfyui import video_overlay
from scripts.config.comfyui.workflow_overrides import LTXWorkflowOverrides, patch_image, workflow
from scripts.config.models import api as model_cfg
from scripts.shared.image_formats import webp_bytes
from scripts.shared.io import atomic

DEFAULT_WORKFLOW = project_cfg.SCRIPTS_DIR / "config/comfyui/video_ltx2_5_i2v_default.json"
SUBMIT_TIMEOUT = 30
POLL_TIMEOUT = 900
NOVA_UNET = model_cfg.path(model_cfg.ModelId.SDCPP_NOVA3DCGXL_ILV90_Q4_K.value).name
SDXL_CLIP_L = model_cfg.path(model_cfg.ModelId.SDCPP_CLIP_L.value).name
SDXL_CLIP_G = model_cfg.path(model_cfg.ModelId.SDCPP_CLIP_G.value).name
SDXL_VAE = model_cfg.path(model_cfg.ModelId.SDCPP_XLVAEC_C91.value).name


def _video_graph(request: dict[str, Any]) -> dict[str, Any]:
    """The saved LTX workflow as an API graph with the workspace request applied."""
    saved = json.loads(DEFAULT_WORKFLOW.read_text(encoding="utf-8"))
    patch_image(saved, video_overlay.image() or None)
    prompt = request.get("prompt") or video_overlay.prompt() or None
    overrides = LTXWorkflowOverrides(
        prompt=prompt, seconds=request.get("seconds"), fps=request.get("fps"), resolution=request.get("resolution")
    )
    return workflow(saved, overrides)


def image_graph(request: dict[str, Any], *, lora_folder: Path | None = None) -> dict[str, Any]:
    """The Nova3D SDXL graph: GGUF unet with separately loaded clip and VAE safetensors."""
    graph: dict[str, Any] = {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": NOVA_UNET}},
        "2": {
            "class_type": "DualCLIPLoaderGGUF",
            "inputs": {"clip_name1": SDXL_CLIP_L, "clip_name2": SDXL_CLIP_G, "type": "sdxl"},
        },
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": SDXL_VAE}},
        "9": {
            "class_type": "EmptyLatentImage",
            "inputs": {
                "width": int(request.get("width") or 1024),
                "height": int(request.get("height") or 1024),
                "batch_size": 1,
            },
        },
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["3", 0]}},
        "12": {"class_type": "SaveImage", "inputs": {"images": ["11", 0], "filename_prefix": "nova3d"}},
    }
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
    graph["6"] = {"class_type": "CLIPTextEncode", "inputs": {"text": request.get("prompt") or "", "clip": clip_ref}}
    graph["7"] = {"class_type": "CLIPTextEncode", "inputs": {"text": request.get("negative") or "", "clip": clip_ref}}
    graph["10"] = {
        "class_type": "KSampler",
        "inputs": {
            "model": model_ref,
            "positive": ["6", 0],
            "negative": ["7", 0],
            "latent_image": ["9", 0],
            "seed": int(request.get("seed") or 42),
            "steps": int(request.get("steps") or 20),
            "cfg": float(request.get("cfg_scale") or request.get("cfg") or 7.0),
            "sampler_name": request.get("sampler_name") or "euler",
            "scheduler": "normal",
            "denoise": 1.0,
        },
    }
    return graph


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
    """SaveVideo reports its file under the images key with video metadata, not a videos key."""
    keys = (kind, "images") if kind == "videos" else (kind,)
    for node in entry.get("outputs", {}).values():
        for key in keys:
            for item in node.get(key, []):
                if kind == "videos" and not str(item.get("filename", "")).lower().endswith((".mp4", ".webm", ".mov")):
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
    if backend == "comfyui-image":
        graph, kind, key = image_graph(request), "images", "image"
        folder = output_dir / "image" / "comfyui"
    elif backend == "comfyui-video":
        graph, kind, key = _video_graph(request), "videos", "video"
        folder = output_dir / "video" / "comfyui"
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
