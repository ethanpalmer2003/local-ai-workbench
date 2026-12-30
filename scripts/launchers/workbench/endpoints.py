"""Workbench service endpoints: the one owner of ports, launch commands and gateway exposure."""

from dataclasses import dataclass

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS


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
OPEN_WEBUI_ENDPOINT = ServiceEndpoint(base_cfg.OPEN_WEBUI.port, listener_kind="external", gateway=True)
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
    "strata": ServiceEndpoint(
        coding_clients.STRATA_SERVICE.port, "strata", launch="bat/windows/launch_strata_pi_agent.bat"
    ),
    "openwebui": OPEN_WEBUI_ENDPOINT,
}


def service_categories(service_id: str) -> tuple[str, ...]:
    """The catalog categories whose default framework is one service."""
    return tuple(category for category, framework in DEFAULT_FRAMEWORKS.items() if framework == service_id)


SERVICE_ENDPOINTS: dict[str, ServiceEndpoint] = {
    service_id: endpoint for service_id, endpoint in ALL_SERVICE_ENDPOINTS.items() if service_categories(service_id)
}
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
