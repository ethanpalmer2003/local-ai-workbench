"""In-process lazy listeners Workbench hosts for local coding frameworks."""

from scripts.config import launcher_base as base_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.launchers import polystrata_proxy, proxy_lazy
from scripts.launchers.llamacpp import llamacpp_proxy

SERVICES = ("llamacpp", "polystrata")


def start(service_id: str, *, public_port: int, internal_port: int) -> proxy_lazy.ThreadedProxy:
    """Bind one lazy listener on a Workbench thread, without spawning a proxy process."""
    if service_id == "llamacpp":
        backend = llamacpp_proxy.backend_for_service(public_port, internal_port)
        return proxy_lazy.start_lazy_proxy(
            llamacpp_proxy.Handler,
            backend,
            base_cfg.LLAMACPP_SERVICE.listen_ip,
            public_port,
            backend.port,
            llamacpp_proxy.TAG,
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
        )
    raise ValueError(f"{service_id} has no in-process lazy listener")
