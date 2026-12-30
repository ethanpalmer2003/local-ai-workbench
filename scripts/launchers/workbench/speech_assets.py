"""Workbench-owned speech workspace and shared browser asset routes."""

import json
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.launchers.speech.asr.shared import practice_models

SPEECH_DIR = project_cfg.WORKBENCH_SPEECH_UI_DIR
BROWSER_DIR = project_cfg.WORKBENCH_BROWSER_UI_DIR
HTML = "text/html; charset=utf-8"
JS = "text/javascript"
CSS = "text/css"

ROUTES: dict[str, tuple[Path, str]] = {
    "/practice": (SPEECH_DIR / "speech.html", HTML),
    "/fullstacktest": (SPEECH_DIR / "speech.html", HTML),
    "/fullstacktest/": (SPEECH_DIR / "speech.html", HTML),
    "/comparison": (SPEECH_DIR / "speech.html", HTML),
    "/comparison/": (SPEECH_DIR / "speech.html", HTML),
    "/modelsettings": (SPEECH_DIR / "speech.html", HTML),
    "/modelsettings/": (SPEECH_DIR / "speech.html", HTML),
    "/speech.css": (SPEECH_DIR / "speech.css", CSS),
    "/shared/io.css": (project_cfg.WORKBENCH_SHARED_CSS, CSS),
    "/practice-models.js": (SPEECH_DIR / "practice-models.js", JS),
    "/practice.js": (SPEECH_DIR / "practice.js", JS),
    "/practice-chat.js": (SPEECH_DIR / "practice-chat.js", JS),
    "/practice-status.js": (SPEECH_DIR / "practice-status.js", JS),
    "/practice-worklet.js": (SPEECH_DIR / "practice-worklet.js", JS),
    "/comparison.js": (SPEECH_DIR / "audiocpp_comparison.js", JS),
    "/comparison-pickers.js": (SPEECH_DIR / "comparison_pickers.js", JS),
    "/image-comparison.js": (SPEECH_DIR / "image_comparison.js", JS),
    "/shared/browser/image_generation.js": (BROWSER_DIR / "image_generation.js", JS),
    "/shared/browser/pcm_audio.js": (BROWSER_DIR / "pcm_audio.js", JS),
    "/shared/browser/speech_client.js": (BROWSER_DIR / "speech_client.js", JS),
    "/shared/browser/speech_tools.js": (BROWSER_DIR / "speech_tools.js", JS),
    "/shared/browser/video_generation.js": (BROWSER_DIR / "video_generation.js", JS),
    "/shared/browser/workspace_lifecycle.js": (BROWSER_DIR / "workspace_lifecycle.js", JS),
}


def entry(path: str) -> tuple[Path, str] | None:
    """The file and content type behind one route, or None when it is not a UI asset route."""
    return ROUTES.get(path)


def read(path: str) -> tuple[bytes, str] | None:
    """Read one asset route for the speech proxies and standalone speech servers."""
    item = entry(path)
    return (item[0].read_bytes(), item[1]) if item is not None else None


PRACTICE_MANAGEMENT_ROUTES = frozenset(
    {
        "/practice/models",
        "/workspace/lifecycle",
        "/workspace/restart",
        "/workspace/delivery",
        "/proxy/comparison-catalog",
        "/proxy/speech-models",
    }
)

NON_PRACTICE_MOUNTED_ROUTES = frozenset(
    {
        "/",
        "/fullstacktest",
        "/fullstacktest/",
        "/comparison",
        "/comparison/",
        "/modelsettings",
        "/modelsettings/",
        "/comparison.js",
        "/comparison-pickers.js",
        "/image-comparison.js",
        "/manifest.webmanifest",
        "/props",
        "/slots",
    }
)


def _asset_path(request_path: str) -> Path | None:
    """Resolve one workbench UI asset path inside the UI folder."""
    ui_dir = project_cfg.WORKBENCH_UI_DIR
    relative = request_path.lstrip("/") or "index.html"
    target = (ui_dir / relative).resolve()
    if not target.is_relative_to(ui_dir.resolve()) or not target.is_file():
        return None
    return target


def _practice_mount(path: str) -> str | None:
    """Workspace path when a request targets the mounted speech surfaces, else None."""
    pure = path.split("?", 1)[0]
    if pure == "/" and "ui=llama" in path.split("?", 1)[-1]:
        return path
    if pure.startswith("/gateway/") or (pure.startswith("/api/") and not pure.startswith("/api/extra/")):
        return None
    if entry(pure) is None and _asset_path(pure) is not None:
        return None
    return path


def _practice_public(mount_path: str) -> bool:
    """True only for the practice page assets and speech use, not test pages or management."""
    pure = mount_path.split("?", 1)[0]
    return pure not in PRACTICE_MANAGEMENT_ROUTES | NON_PRACTICE_MOUNTED_ROUTES and not pure.startswith("/slots/")


def _speech_names_other_model(body: bytes | None) -> bool:
    """True when a speech request names a model other than the selected practice TTS model."""
    if not body:
        return False
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        return False
    if not isinstance(payload, dict):
        return False
    if payload.get("_comparison") is True:
        return True
    model = payload.get("model")
    return bool(model) and model != practice_models.tts_spec()["id"]
