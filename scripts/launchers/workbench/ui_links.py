"""Workbench Links table rows: local UI routes, gateways, proxies and direct URLs."""

from scripts.config import launcher_base as base_cfg
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.download.frameworks.framework_catalog import active_service_ids
from scripts.launchers.workbench.endpoints import (
    ALL_SERVICE_ENDPOINTS,
    LISTENER_ENDPOINTS,
    SERVICE_ENDPOINTS,
    ServiceEndpoint,
    gateway_href,
)

UI_ROUTES: dict[str, str] = {
    "practice": "/practice",
    "fullstacktest": "/fullstacktest/",
    "comparison": "/comparison/",
    "modelsettings": "/modelsettings/",
    "llama_ui": "/?ui=llama",
    "kobold_lite": "/gateway/koboldcpp/",
}
SERVICE_PRESENTATION: dict[str, tuple[str, str]] = {
    "audiocpp": ("AudioCpp", "Proxy UI and native server UI"),
    "sdcpp": ("SdCpp", "Proxy UI and native server UI"),
    "llamacpp": ("llama.cpp", ""),
    "comfyui": ("ComfyUI", "Default ComfyUI UI"),
    "polystrata": ("PolyStrata", "Default coding backend UI and API"),
    "koboldcpp": ("KoboldCpp", "Lite proxy UI and native KoboldCpp UI"),
    "openwebui": ("Open WebUI", "Optional chat UI"),
}


def _local_url(port: int, path: str = "/") -> str:
    return f"http://127.0.0.1:{port}{path}"


def _service_row(service_id: str, endpoint: ServiceEndpoint) -> dict[str, str]:
    label, note = SERVICE_PRESENTATION.get(service_id, (service_id, ""))
    if service_id == "llamacpp":
        note = "Proxy mode" if endpoint.internal_port is not None else "Server mode"
    direct_port = endpoint.internal_port if endpoint.internal_port is not None else endpoint.port
    return {
        "id": service_id,
        "label": label,
        "service": service_id,
        "gateway": gateway_href(service_id),
        "proxy": _local_url(endpoint.port) if endpoint.internal_port is not None else "",
        "direct": _local_url(direct_port),
        "note": note,
        "active": service_id in active_service_ids(),
    }


def _kobold_lite_row() -> dict[str, str]:
    endpoint = ALL_SERVICE_ENDPOINTS["koboldcpp"]
    proxy = _local_url(endpoint.internal_port) if endpoint.internal_port is not None else ""
    return {
        "id": "kobold_lite",
        "label": "Kobold Lite",
        "service": "koboldcpp",
        "href": UI_ROUTES["kobold_lite"],
        "gateway": gateway_href("koboldcpp"),
        "proxy": proxy,
        "direct": _local_url(endpoint.port),
        "note": "Lite proxy UI and native KoboldCpp UI",
        "active": "koboldcpp" in active_service_ids(),
    }


def ui_links() -> dict[str, list[dict[str, object]]]:
    """Every workbench UI and every framework UI at gateway, proxy and direct levels."""
    active = active_service_ids()
    workbench = [
        {
            "id": "llama_ui",
            "label": "Llama UI",
            "service": "llamacpp",
            "href": UI_ROUTES["llama_ui"],
            "direct": _local_url(base_cfg.WORKBENCH.port, UI_ROUTES["llama_ui"]),
            "note": "llama.cpp UI with speech",
            "active": "llamacpp" in active,
        },
        _kobold_lite_row(),
    ]
    default_services = set(DEFAULT_FRAMEWORKS.values())
    ordered_ids = [service_id for service_id in SERVICE_PRESENTATION if service_id in SERVICE_ENDPOINTS]
    ordered_ids += [service_id for service_id in SERVICE_ENDPOINTS if service_id not in SERVICE_PRESENTATION]
    services = [
        _service_row(service_id, SERVICE_ENDPOINTS[service_id])
        for service_id in ordered_ids
        if service_id in default_services
    ]
    services.append(_service_row("openwebui", LISTENER_ENDPOINTS["openwebui"]))
    workbench.sort(key=lambda row: row["label"].casefold())
    services.sort(key=lambda row: row["label"].casefold())
    return {"workbench": workbench, "services": services}
