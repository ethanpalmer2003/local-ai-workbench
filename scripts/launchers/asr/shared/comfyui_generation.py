"""ComfyUI video generation for the speech workspace, over its HTTP API."""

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
    # SaveVideo reports its file under the images key with video metadata, not a videos key
    keys = (kind, "images") if kind == "videos" else (kind,)
    for node in entry.get("outputs", {}).values():
        for key in keys:
            for item in node.get(key, []):
                if kind == "videos" and not str(item.get("filename", "")).lower().endswith((".mp4", ".webm", ".mov")):
                    continue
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


def generate(base: str, request: dict[str, Any], video_dir: Path) -> dict[str, Any]:
    """Generate one video through ComfyUI, save the output like the sd.cpp proxy does, and describe it."""
    if request.get("backend") != "comfyui-video":
        raise ValueError("Choose the ComfyUI video backend")
    graph = video_graph(request)
    prompt_id = _submit(base, graph)
    entry = _wait(base, prompt_id)
    item = _output_file(entry, "videos")
    raw = _fetch(base, item)
    video_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    suffix = Path(str(item["filename"])).suffix or ".mp4"
    saved = video_dir / f"comfyui_{stamp}{suffix}"
    saved.write_bytes(raw)
    return {"video": {"filename": saved.name, "b64": base64.b64encode(raw).decode()}, "saved": saved.name}
