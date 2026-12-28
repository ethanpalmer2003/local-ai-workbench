"""Workbench Links tab rows: local UI routes, gateways, proxies and direct URLs."""

from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.launchers.workbench.endpoints import SERVICE_ENDPOINTS, ServiceEndpoint, gateway_href

UI_ROUTES: dict[str, str] = {
    "practice": "/practice?embed=workbench",
    "practice_page": "/practice",
    "speech_test": "/test/?embed=workbench",
    "speech_test_page": "/test/",
    "tts_comparison": "/test/?embed=comparison",
    "llama_ui": "/?ui=llama",
    "open_webui": "http://127.0.0.1:8080",
    "kobold_lite": "/gateway/koboldcpp/",
    "speech_settings": "/test/?embed=settings",
}
SERVICE_PRESENTATION: dict[str, tuple[str, str]] = {
    "audiocpp": ("AudioCpp", "Proxy UI and native server UI"),
    "sdcpp": ("SdCpp", "Proxy UI and native server UI"),
    "llamacpp": ("llama.cpp", ""),
    "comfyui": ("ComfyUI", "Default ComfyUI UI"),
    "polystrata": ("PolyStrata", "Default coding backend UI and API"),
    "koboldcpp": ("KoboldCpp", "Lite proxy UI and native KoboldCpp UI"),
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
        "gateway": gateway_href(service_id),
        "proxy": _local_url(endpoint.port) if endpoint.internal_port is not None else "",
        "direct": _local_url(direct_port),
        "note": note,
    }


def ui_links() -> dict[str, list[dict[str, str]]]:
    """Every workbench UI and every framework UI at gateway, proxy and direct levels."""
    workbench = [
        {"id": "workbench", "label": "Workbench", "href": "/", "note": "This dashboard"},
        {
            "id": "practice",
            "label": "Language practice",
            "href": UI_ROUTES["practice_page"],
            "note": "Speech workspace",
        },
        {
            "id": "speech_test",
            "label": "Full stack test",
            "href": UI_ROUTES["speech_test_page"],
            "note": "Speech test page",
        },
        {
            "id": "tts_comparison",
            "label": "Compare voices and models",
            "href": UI_ROUTES["tts_comparison"],
            "note": "TTS comparison",
        },
        {
            "id": "speech_settings",
            "label": "Speech settings",
            "href": UI_ROUTES["speech_settings"],
            "note": "Stage settings",
        },
        {"id": "llama_ui", "label": "Llama UI", "href": UI_ROUTES["llama_ui"], "note": "llama.cpp UI with speech"},
        {
            "id": "kobold_lite",
            "label": "Kobold Lite",
            "href": UI_ROUTES["kobold_lite"],
            "note": "KoboldCpp Lite through the gateway",
        },
    ]
    default_services = set(DEFAULT_FRAMEWORKS.values())
    ordered_ids = [service_id for service_id in SERVICE_PRESENTATION if service_id in SERVICE_ENDPOINTS]
    ordered_ids += [service_id for service_id in SERVICE_ENDPOINTS if service_id not in SERVICE_PRESENTATION]
    services = [
        _service_row(service_id, SERVICE_ENDPOINTS[service_id])
        for service_id in ordered_ids
        if service_id in default_services
    ]
    services.append(
        {
            "id": "openwebui",
            "label": "Open WebUI",
            "gateway": "",
            "proxy": "",
            "direct": UI_ROUTES["open_webui"],
            "note": "Optional external UI",
        }
    )
    return {"workbench": workbench, "services": services}
