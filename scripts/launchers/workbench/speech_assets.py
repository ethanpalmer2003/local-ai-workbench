"""Workbench-owned speech workspace and shared browser asset routes."""

from pathlib import Path

from scripts.config import project_config as project_cfg

SPEECH_DIR = project_cfg.WORKBENCH_SPEECH_UI_DIR
BROWSER_DIR = project_cfg.WORKBENCH_BROWSER_UI_DIR
SHARED_DIR = project_cfg.WORKBENCH_UI_DIR / "shared"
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
    "/shared/io.css": (SHARED_DIR / "io.css", CSS),
    "/practice-models.js": (SPEECH_DIR / "practice-models.js", JS),
    "/practice.js": (SPEECH_DIR / "practice.js", JS),
    "/practice-chat.js": (SPEECH_DIR / "practice-chat.js", JS),
    "/practice-status.js": (SPEECH_DIR / "practice-status.js", JS),
    "/practice-worklet.js": (SPEECH_DIR / "practice-worklet.js", JS),
    "/comparison.js": (SPEECH_DIR / "audiocpp_comparison.js", JS),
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
