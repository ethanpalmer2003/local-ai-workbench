"""Native readiness routes shared by launchers, proxies, downloads and benchmark clients."""

from typing import cast

from scripts.config import launcher_config as cfg
from scripts.shared.wait import http_ready

ROUTES = {
    "llamacpp": "/health",
    "audiocpp": "/health",
    "sdcpp": "/v1/models",
    "koboldcpp": "/api/v1/model",
    "strata": "/v1/models",
}


def ready_url(backend: str, port: int, host: str = "127.0.0.1") -> str:
    return f"http://{host}:{port}{ROUTES[backend]}"


def backend_for_port(port: int) -> str:
    """Which backend answers on this port. KoboldCpp serves no /health, so a wrong guess reads as down."""
    if port in (cfg.SDCPP_SERVICE.port, cfg.SDCPP_SERVICE.internal_port):
        return "sdcpp"
    if port in (cfg.KOBOLDCPP_SERVICE.streaming_ui_port, cast(int, cfg.KOBOLDCPP_KCPPS_ARGS["port"])):
        return "koboldcpp"
    return "llamacpp"


def backend_running(port: int, timeout: float = 2.0, *, backend: str | None = None) -> bool:
    """True if the backend's shared readiness route answers right now.

    - Generic check for any backend (llamacpp 9931, audiocpp 8889, sdcpp 1235,
      koboldcpp 5001, ports from cfg)
    - Session-locality check for llamacpp: an agent that's still talking while
      this returns False is NOT being served by the local llama-server.
    """
    selected = backend or backend_for_port(port)
    return http_ready(ready_url(selected, port), timeout=timeout)


def llama_server_running(timeout: float = 2.0) -> bool:
    """backend_running(cfg.LLAMACPP_SERVICE.port). Kept as the named session-locality check."""
    return backend_running(cfg.LLAMACPP_SERVICE.port, timeout=timeout)
