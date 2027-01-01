"""Workbench service endpoints: the one owner of ports, launch commands and gateway exposure."""

from dataclasses import dataclass

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.shared.processes import ready_url


@dataclass(frozen=True)
class ServiceEndpoint:
    """One configured service endpoint. Categories come from the category default frameworks."""

    port: int
    backend: str | None = None
    internal_port: int | None = None
    launch: str = ""
    gateway: bool = False
    listener_kind: str = "proxy"


def _llamacpp_internal_port() -> int | None:
    service = base_cfg.LLAMACPP_SERVICE
    return int(service.internal_port) if service.mode == base_cfg.ServiceMode.PROXY else None


COMFYUI_BAT = "bat/windows/browser/comfyui/launch_comfyui.bat"
OPEN_WEBUI_ENDPOINT = ServiceEndpoint(
    base_cfg.OPEN_WEBUI.port, "openwebui", base_cfg.OPEN_WEBUI.internal_port, gateway=True
)
ALL_SERVICE_ENDPOINTS: dict[str, ServiceEndpoint] = {
    "llamacpp": ServiceEndpoint(
        base_cfg.LLAMACPP_SERVICE.port,
        "llamacpp",
        _llamacpp_internal_port(),
        launch="bat/windows/launch_llamacpp_pi_agent.bat",
        gateway=True,
    ),
    "audiocpp": ServiceEndpoint(
        speech_cfg.AUDIOCPP_SERVICE.port, "audiocpp", speech_cfg.AUDIOCPP_SERVICE.internal_port, gateway=True
    ),
    "sdcpp": ServiceEndpoint(
        base_cfg.SDCPP_SERVICE.port,
        "sdcpp",
        base_cfg.SDCPP_SERVICE.internal_port,
        launch="bat/windows/browser/launch_sdcpp.bat",
        gateway=True,
    ),
    "comfyui": ServiceEndpoint(
        base_cfg.COMFYUI_PORT, "comfyui", base_cfg.COMFYUI_INTERNAL_PORT, launch=COMFYUI_BAT, gateway=True
    ),
    "koboldcpp": ServiceEndpoint(
        speech_cfg.KOBOLDCPP_PORT,
        "koboldcpp",
        speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port,
        launch="bat/windows/browser/launch_kobold.bat",
        gateway=True,
    ),
    "polystrata": ServiceEndpoint(
        coding_clients.POLYSTRATA_SERVICE.port,
        "polystrata",
        coding_clients.POLYSTRATA_SERVICE.internal_port,
        launch=coding_clients.POLYSTRATA_SERVICE.launcher,
        gateway=True,
    ),
    "openwebui": OPEN_WEBUI_ENDPOINT,
}


def service_categories(service_id: str) -> tuple[str, ...]:
    """The catalog categories whose default framework is one service."""
    return tuple(category for category, framework in DEFAULT_FRAMEWORKS.items() if framework == service_id)


SERVICE_ENDPOINTS: dict[str, ServiceEndpoint] = dict(ALL_SERVICE_ENDPOINTS)
KOBOLDCPP_LISTENER = ServiceEndpoint(
    speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port,
    "koboldcpp_lite",
    speech_cfg.KOBOLDCPP_PORT,
    launch="bat/windows/browser/launch_kobold.bat",
    gateway=True,
)
ASR_LISTENER = ServiceEndpoint(speech_cfg.ASR_SERVICE.port, "asr", listener_kind="built")
LISTENER_ENDPOINTS: dict[str, ServiceEndpoint] = {
    **SERVICE_ENDPOINTS,
    "koboldcpp": KOBOLDCPP_LISTENER,
    "asr": ASR_LISTENER,
    "openwebui": OPEN_WEBUI_ENDPOINT,
}


def gateway_href(service_id: str) -> str:
    """The token-gated workbench gateway UI path for a gateway-enabled service, else empty."""
    endpoint = ALL_SERVICE_ENDPOINTS.get(service_id)
    return f"/gateway/{service_id}/" if endpoint is not None and endpoint.gateway else ""


LOCAL_LISTENERS = ("asr", "audiocpp", "comfyui", "koboldcpp", "llamacpp", "openwebui", "polystrata", "sdcpp")


def is_external_listener(service_id: str) -> bool:
    """Whether the service endpoint is an external listener the Workbench only toggles."""
    endpoint = LISTENER_ENDPOINTS.get(service_id)
    return endpoint is not None and endpoint.listener_kind == "external"


def service_endpoint(service_id: str) -> str:
    """The readiness URL of one configured service."""
    endpoint = LISTENER_ENDPOINTS[service_id]
    if endpoint.backend:
        return ready_url(endpoint.backend, endpoint.port)
    return f"http://127.0.0.1:{endpoint.port}/"


def gateway_port(service_id: str) -> int | None:
    """Loopback port behind the gateway for one service, or None when the service is unknown.

    Kobold's gateway port is its Lite UI server. Practice never reaches here: mounted paths dispatch in-process.
    """
    endpoint = ALL_SERVICE_ENDPOINTS.get(service_id)
    if endpoint is None or not endpoint.gateway:
        return None
    if service_id == "koboldcpp" and endpoint.internal_port is not None:
        return endpoint.internal_port
    return endpoint.port
