"""Lazy Open WebUI chat proxy hosted by Workbench. the backend stays stopped until a page request."""

from pathlib import Path
from subprocess import Popen
from typing import Any

from src.config import launcher_base as base_cfg
from src.config import project_config as project_cfg
from src.launchers import launch_util, proxy_lazy

TAG = "openwebui-proxy"


class Handler(proxy_lazy.LazyHandler):
    tag = TAG
    models_paths = ()


def open_webui_env(data_dir: Path) -> dict[str, str]:
    """Environment values that keep this Open WebUI process offline with no RAG embedding downloads."""
    return {
        "DATA_DIR": str(data_dir),
        "OFFLINE_MODE": "true",
        "HF_HUB_OFFLINE": "1",
        "EMBEDDING_MODEL_AUTO_UPDATE": "false",
        "RAG_EMBEDDING_MODEL_AUTO_UPDATE": "false",
    }


def start_openwebui(port: int | None = None) -> Popen[Any]:
    """Start the installed Open WebUI backend on its internal port, or report it unavailable."""
    target = base_cfg.OPEN_WEBUI.internal_port if port is None else port
    data_dir = project_cfg.OPEN_WEBUI_DATA_DIR
    exe = project_cfg.TOOL_BIN_DIR / project_cfg.exe_name("open-webui")
    if not exe.is_file():
        raise RuntimeError("Open WebUI is not installed on this host")
    data_dir.mkdir(parents=True, exist_ok=True)
    return launch_util.launch_process(
        [str(exe), "serve", "--host", base_cfg.OPEN_WEBUI.listen_ip, "--port", str(target)],
        "Open WebUI",
        cwd=str(data_dir),
        env=open_webui_env(data_dir),
    )


def start_listener(
    *, public_port: int | None = None, internal_port: int | None = None, quiet: bool = False
) -> proxy_lazy.ThreadedProxy:
    """Host the lazy Open WebUI listener in Workbench on its public chat UI port."""
    public = base_cfg.OPEN_WEBUI.port if public_port is None else public_port
    internal = base_cfg.OPEN_WEBUI.internal_port if internal_port is None else internal_port
    backend = proxy_lazy.ProcessLazyBackend(
        internal,
        base_cfg.LLAMACPP_SERVICE.idle_timeout_s,
        tag=TAG,
        name="Open WebUI",
        start=lambda: start_openwebui(internal),
        models=lambda: {"object": "list", "data": []},
    )
    return proxy_lazy.start_lazy_proxy(
        Handler, backend, base_cfg.OPEN_WEBUI.listen_ip, public, internal, TAG, quiet=quiet
    )
