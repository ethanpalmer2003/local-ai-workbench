"""Serve the installed native UI through the existing same-origin speech gateway."""

import mimetypes
import threading
from urllib.parse import parse_qs, unquote, urlsplit

from scripts.config import project_config as project_cfg
from scripts.launchers.proxy_util import send_bytes
from scripts.launchers.workbench.ui_links import LLAMA_UI_ROUTE


def route(handler, method, runtime, *, directory=None, sender=None) -> bool:
    """A native UI PWA must not install a worker over the shared workspace origin.

    The chat server loads beside the page, not behind it: the first API call waits on the same
    lifecycle load, so the shell renders instantly instead of after a cold model start.
    """
    if method != "GET" or runtime is None:
        return False
    send = send_bytes if sender is None else sender
    if handler.headers.get("Service-Worker") == "script":
        send(handler, 404, b"Service workers are disabled on the shared speech origin", "text/plain")
        return True
    url = urlsplit(handler.path)
    if url.path == "/llama-ui":
        handler.send_response(302)
        handler.send_header("Location", LLAMA_UI_ROUTE)
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return True
    if url.path == "/llama-speech.js":
        path = project_cfg.component("llamacpp").launcher_dir / "speech-ui" / "speech_ui.js"
        send(handler, 200, path.read_bytes(), "text/javascript")
        return True
    folder = (project_cfg.LLAMACPP_SPEECH_UI_DIR if directory is None else directory).resolve()
    asset = (folder / unquote(url.path).lstrip("/")).resolve()
    if asset.is_relative_to(folder) and asset.is_file() and asset.name != "index.html":
        send(handler, 200, asset.read_bytes(), mimetypes.guess_type(asset.name)[0] or "application/octet-stream")
        return True
    if url.path != "/" or parse_qs(url.query).get("ui") != ["llama"]:
        return False
    index = folder / "index.html"
    if not index.is_file():
        raise RuntimeError(
            f"Build the native speech UI first; see {project_cfg.repo_relative(project_cfg.SPEECH_UI_DOC)}"
        )
    threading.Thread(target=runtime.load, args=("llm",), daemon=True).start()
    page = index.read_text(encoding="utf-8")
    scripts = "".join(
        f'<script src="{path}"></script>'
        for path in (
            "/shared/browser/pcm_audio.js",
            "/shared/browser/speech_tools.js",
            "/shared/browser/speech_client.js",
            "/llama-speech.js",
        )
    )
    if "</head>" not in page:
        raise RuntimeError("Native llama-ui HTML has no head; speech integration not injected")
    send(handler, 200, page.replace("</head>", scripts + "</head>", 1).encode(), "text/html; charset=utf-8")
    return True
