"""Workbench Links tab rows: local UI routes, gateways, proxies and direct URLs."""

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS

UI_ROUTES: dict[str, str] = {
    "practice": "/practice?embed=workbench",
    "practice_page": "/practice",
    "speech_test": "/test/?embed=workbench",
    "tts_comparison": "/test/?embed=comparison",
    "llama_ui": "/?ui=llama",
    "open_webui": "http://127.0.0.1:8080",
    "kobold_lite": "/gateway/koboldcpp/",
    "speech_settings": "/test/?embed=settings",
}


def _local_url(port: int, path: str = "/") -> str:
    return f"http://127.0.0.1:{port}{path}"


def ui_links() -> dict[str, list[dict[str, str]]]:
    """Every workbench UI and every framework UI at gateway, proxy and direct levels."""
    llamacpp = base_cfg.LLAMACPP_SERVICE
    llama_proxy = _local_url(llamacpp.port) if llamacpp.mode == base_cfg.ServiceMode.PROXY else ""
    llama_direct = _local_url(llamacpp.internal_port if llamacpp.mode == base_cfg.ServiceMode.PROXY else llamacpp.port)
    workbench = [
        {"id": "workbench", "label": "Workbench", "href": "/", "note": "This dashboard"},
        {
            "id": "practice",
            "label": "Language practice",
            "href": UI_ROUTES["practice_page"],
            "note": "Speech workspace",
        },
        {"id": "speech_test", "label": "Full stack test", "href": "/test/", "note": "Speech test page"},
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
    all_services = [
        {
            "id": "audiocpp",
            "label": "AudioCpp",
            "gateway": "/gateway/audiocpp/",
            "proxy": _local_url(speech_cfg.AUDIOCPP_SERVICE.port),
            "direct": _local_url(int(speech_cfg.AUDIOCPP_SERVICE.internal_port)),
            "note": "Proxy UI and native server UI",
        },
        {
            "id": "sdcpp",
            "label": "SdCpp",
            "gateway": "/gateway/sdcpp/",
            "proxy": _local_url(base_cfg.SDCPP_SERVICE.port),
            "direct": _local_url(int(base_cfg.SDCPP_SERVICE.internal_port)),
            "note": "Proxy UI and native server UI",
        },
        {
            "id": "llamacpp",
            "label": "llama.cpp",
            "gateway": "/gateway/llamacpp/",
            "proxy": llama_proxy,
            "direct": llama_direct,
            "note": f"{llamacpp.mode.value.capitalize()} mode",
        },
        {
            "id": "comfyui",
            "label": "ComfyUI",
            "gateway": "/gateway/comfyui/",
            "proxy": "",
            "direct": _local_url(base_cfg.COMFYUI_PORT),
            "note": "Default ComfyUI UI",
        },
        {
            "id": "polystrata",
            "label": "PolyStrata",
            "gateway": "",
            "proxy": "",
            "direct": _local_url(coding_clients.POLYSTRATA_SERVICE.port),
            "note": "Default coding backend UI and API",
        },
        {
            "id": "koboldcpp",
            "label": "KoboldCpp",
            "gateway": "/gateway/koboldcpp/",
            "proxy": _local_url(
                speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port, speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_path or "/"
            ),
            "direct": _local_url(speech_cfg.KOBOLDCPP_PORT),
            "note": "Lite proxy UI and native KoboldCpp UI",
        },
        {
            "id": "openwebui",
            "label": "Open WebUI",
            "gateway": "",
            "proxy": "",
            "direct": UI_ROUTES["open_webui"],
            "note": "Optional external UI",
        },
    ]
    services = [row for row in all_services if row["id"] in default_services or row["id"] == "openwebui"]
    return {"workbench": workbench, "services": services}
