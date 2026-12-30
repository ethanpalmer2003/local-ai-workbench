"""Lazy ComfyUI proxy hosted by Workbench, with the backend on an internal port."""

from scripts.config import launcher_base as base_cfg
from scripts.launchers import proxy_lazy
from scripts.launchers.llamacpp import language_practice

TAG = "comfyui-proxy"


class Handler(proxy_lazy.LazyHandler):
    tag = TAG
    models_paths = ()


def start_listener(
    *, public_port: int | None = None, internal_port: int | None = None, quiet: bool = False
) -> proxy_lazy.ThreadedProxy:
    """Host the lazy ComfyUI listener in Workbench. ComfyUI starts on the first non-control request."""
    public = base_cfg.COMFYUI_PORT if public_port is None else public_port
    internal = base_cfg.COMFYUI_INTERNAL_PORT if internal_port is None else internal_port
    backend = proxy_lazy.ProcessLazyBackend(
        internal,
        base_cfg.LLAMACPP_SERVICE.idle_timeout_s,
        tag=TAG,
        name="ComfyUI",
        start=lambda: language_practice.start_comfyui(internal),
        models=lambda: {"object": "list", "data": []},
    )
    return proxy_lazy.start_lazy_proxy(Handler, backend, "127.0.0.1", public, internal, TAG, quiet=quiet)
