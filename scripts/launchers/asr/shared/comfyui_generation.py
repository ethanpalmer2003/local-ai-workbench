"""ComfyUI image and video generation for the speech workspace, over its HTTP API."""

import base64
import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from scripts.config import local_overlay
from scripts.config import project_config as project_cfg
from scripts.config.comfyui.workflow_overrides import LTXWorkflowOverrides, patch_image, workflow
from scripts.launchers import launcher_config as cfg

DEFAULT_WORKFLOW = project_cfg.SCRIPTS_DIR / "config/comfyui/video_ltx2_5_i2v_default.json"
SUBMIT_TIMEOUT = 30
POLL_TIMEOUT = 900


def video_graph(request: dict[str, Any]) -> dict[str, Any]:
    """The saved LTX workflow as an API graph with the workspace request applied."""
    saved = json.loads(DEFAULT_WORKFLOW.read_text(encoding="utf-8"))
    patch_image(saved, local_overlay.setting("video.image", "") or None)
    prompt = request.get("prompt") or local_overlay.setting("video.prompt", "") or None
    overrides = LTXWorkflowOverrides(
        prompt=prompt, seconds=request.get("seconds"), fps=request.get("fps"), resolution=request.get("resolution")
    )
    return workflow(saved, overrides)


def image_graph(request: dict[str, Any]) -> dict[str, Any]:
    """A Nova3D SDXL txt2img graph through the GGUF checkpoint loader, with the sd.cpp proxy defaults."""
    defaults = cfg.SDCPP_REQUEST_DEFAULTS
    prompt = cfg.SDCPP_PROXY_PROMPT.build(request.get("prompt") or None)
    width = int(request.get("width") or defaults["width"])
    height = int(request.get("height") or defaults["height"])
    return {
        "1": {"class_type": "CheckpointLoaderGGUF", "inputs": {"ckpt_name": Path(cfg.SDCPP_MODELS["nova3d-q4"]).name}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": str(defaults["negative_prompt"]), "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "5": {
            "class_type": "KSampler",
            "inputs": {
                "seed": int(request.get("seed") or defaults["seed"]),
                "steps": int(request.get("steps") or defaults["steps"]),
                "cfg": float(request.get("cfg_scale") or defaults["cfg_scale"]),
                "sampler_name": str(defaults["sampler_name"]),
                "scheduler": "normal",
                "denoise": 1.0,
                "model": ["1", 0],
                "positive": ["2", 0],
                "negative": ["3", 0],
                "latent_image": ["4", 0],
            },
        },
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"filename_prefix": "workspace/comfyui-nova", "images": ["6", 0]}},
    }


def _submit(base: str, graph: dict[str, Any]) -> str:
    response = requests.post(
        base + "/prompt", json={"prompt": graph, "client_id": uuid.uuid4().hex}, timeout=SUBMIT_TIMEOUT
    )
    submitted = response.json()
    if response.status_code != 200:
        raise RuntimeError(f"ComfyUI rejected the workflow: {submitted}")
    return str(submitted["prompt_id"])


def _wait(base: str, prompt_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + POLL_TIMEOUT
    while time.monotonic() < deadline:
        entry = requests.get(base + "/history/" + prompt_id, timeout=SUBMIT_TIMEOUT).json().get(prompt_id)
        if entry:
            status = entry.get("status", {})
            if status.get("status_str") == "success":
                return entry
            if status.get("status_str") == "error":
                messages = [str(m.get("exception_message", m)) for m in status.get("messages", [])]
                raise RuntimeError(f"ComfyUI execution failed: {'; '.join(messages) or entry}")
        time.sleep(2)
    raise TimeoutError("ComfyUI generation exceeded 900 seconds")


def _output_file(entry: dict[str, Any], kind: str) -> dict[str, Any]:
    for node in entry.get("outputs", {}).values():
        for item in node.get(kind, []):
            return item
    raise RuntimeError(f"ComfyUI produced no {kind} output: {entry}")


def _fetch(base: str, item: dict[str, Any]) -> bytes:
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


def generate(base: str, request: dict[str, Any], image_dir: Path, video_dir: Path) -> dict[str, Any]:
    """Generate one image or video through ComfyUI, save the output like the sd.cpp proxy does, and describe it."""
    backend = request.get("backend")
    if backend == "comfyui-video":
        graph, kind, folder, key = video_graph(request), "videos", video_dir, "video"
    elif backend == "comfyui-image":
        graph, kind, folder, key = image_graph(request), "images", image_dir, "data"
    else:
        raise ValueError("Choose the ComfyUI image or video backend")
    entry = _wait(base, _submit(base, graph))
    item = _output_file(entry, kind)
    raw = _fetch(base, item)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    suffix = Path(str(item["filename"])).suffix or (".mp4" if kind == "videos" else ".png")
    saved = folder / f"comfyui_{stamp}{suffix}"
    saved.write_bytes(raw)
    encoded = base64.b64encode(raw).decode()
    if kind == "images":
        return {"data": [{"b64_json": encoded}], "saved": saved.name}
    return {"video": {"filename": saved.name, "b64": encoded}, "saved": saved.name, "key": key}
