"""In-process lazy listeners Workbench hosts for local coding frameworks."""

from scripts.config import launcher_base as base_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.launchers import comfyui_proxy, openwebui_proxy, polystrata_proxy, proxy_lazy
from scripts.launchers.koboldcpp import kobold_lite
from scripts.launchers.llamacpp import llamacpp_proxy
from scripts.launchers.proxy_util import ThreadedServer
from scripts.launchers.sdcpp import proxy as sdcpp_proxy
from scripts.launchers.speech.both.audiocpp import audiocpp_proxy
from scripts.launchers.workbench import asr_listener

SERVICES = ("asr", "audiocpp", "comfyui", "koboldcpp", "llamacpp", "openwebui", "polystrata", "sdcpp")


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
