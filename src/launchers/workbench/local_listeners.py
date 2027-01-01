"""In-process lazy listeners Workbench hosts for local coding frameworks."""

from src.config import launcher_base as base_cfg
from src.config.coding_agent import clients as coding_clients
from src.launchers import comfyui_proxy, openwebui_proxy, polystrata_proxy, proxy_lazy
from src.launchers.koboldcpp import kobold_lite
from src.launchers.llamacpp import llamacpp_proxy
from src.launchers.proxy_util import ThreadedServer
from src.launchers.sdcpp import proxy as sdcpp_proxy
from src.launchers.speech.both.audiocpp import audiocpp_proxy
from src.launchers.workbench import asr_listener
from src.launchers.workbench.endpoints import LOCAL_LISTENERS

SERVICES = LOCAL_LISTENERS


def start(
    service_id: str,
    *,
    public_port: int,
    internal_port: int | None,
    quiet: bool = False,
    handler: type | None = None,
    upstream: str = "",
) -> proxy_lazy.ThreadedProxy | ThreadedServer:
    """Bind one lazy listener on a Workbench thread, without spawning a proxy process."""
    if service_id == "asr":
        return asr_listener.start_listener(public_port, handler=handler, upstream=upstream, quiet=quiet)
    if internal_port is None:
        raise ValueError(f"{service_id} has no internal port for its listener")
    if service_id == "llamacpp":
        backend = llamacpp_proxy.backend_for_service(public_port, internal_port)
        return proxy_lazy.start_lazy_proxy(
            llamacpp_proxy.Handler,
            backend,
            base_cfg.LLAMACPP_SERVICE.listen_ip,
            public_port,
            backend.port,
            llamacpp_proxy.TAG,
            quiet=quiet,
        )
    if service_id == "polystrata":
        backend = polystrata_proxy.backend_for_service(internal_port)
        return proxy_lazy.start_lazy_proxy(
            polystrata_proxy.Handler,
            backend,
            coding_clients.POLYSTRATA_SERVICE.listen_ip,
            public_port,
            internal_port,
            polystrata_proxy.TAG,
            quiet=quiet,
        )
    if service_id == "audiocpp":
        return audiocpp_proxy.start_listener(public_port=public_port, internal_port=internal_port, quiet=quiet)
    if service_id == "sdcpp":
        return sdcpp_proxy.start_listener(
            public_port=public_port, internal_port=internal_port, extra_args=[], quiet=quiet
        )
    if service_id == "koboldcpp":
        return kobold_lite.start_listener(public_port=public_port, internal_port=internal_port, quiet=quiet)
    if service_id == "comfyui":
        return comfyui_proxy.start_listener(public_port=public_port, internal_port=internal_port, quiet=quiet)
    if service_id == "openwebui":
        return openwebui_proxy.start_listener(public_port=public_port, internal_port=internal_port, quiet=quiet)
    raise ValueError(f"{service_id} has no in-process lazy listener")
