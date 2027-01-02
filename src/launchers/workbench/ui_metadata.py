"""Static workbench metadata served by /api/ui: labels, stage models, routes and launch commands."""

import time
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

from src.config import launcher_base as base_cfg
from src.config import launcher_profiles as profile_cfg
from src.config import launcher_speech as speech_cfg
from src.config.coding_agent import clients as coding_clients
from src.config.llamacpp import profiles as llamacpp_profiles
from src.config.models import api as model_cfg
from src.config.shared import framework_taxonomy, memory_units, speech_views
from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from src.launchers.shared.services.service_lifecycle import (
    DEFAULT_MODE,
    MODE_TITLES,
    MODES,
    SELECT_STAGES,
    STAGE_CATEGORIES,
    STAGE_FAMILIES,
    STAGE_TITLES,
    STAGES,
)
from src.launchers.speech.asr.shared import practice_asr, practice_models, stages
from src.launchers.workbench.endpoints import SERVICE_ENDPOINTS, gateway_href
from src.launchers.workbench.ui_links import SERVICE_PRESENTATION, UI_ROUTES, ui_links

IMAGE_SAMPLERS = ("euler_a", "euler", "heun", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_3m_sde", "uni_pc", "lcm")
SERVICE_BATS: dict[str, str] = {
    service_id: endpoint.launch for service_id, endpoint in SERVICE_ENDPOINTS.items() if endpoint.launch
}
BENCHMARK_BATS = (
    "scripts/windows/benchmarks/benchmark_framework_compare.bat",
    "scripts/windows/benchmarks/benchmark_coding_agent.bat",
)
VIEW_COMMANDS: dict[str, tuple[str, ...]] = {
    "images": (SERVICE_BATS["sdcpp"], SERVICE_BATS["comfyui"]),
    "videogen": (SERVICE_BATS["comfyui"], SERVICE_BATS["sdcpp"]),
    "benchmarks": BENCHMARK_BATS,
}
GATEWAY_LINKS: dict[str, dict[str, str]] = {
    service_id: {"label": service_id, "href": gateway_href(service_id)}
    for service_id, endpoint in SERVICE_ENDPOINTS.items()
    if endpoint.gateway
}
WORKBENCH_VIEW_GROUPS: tuple[dict[str, str], ...] = (
    {"id": "main", "label": "Control"},
    {"id": "data", "label": "Data"},
    {"id": "reference", "label": "Reference"},
    {"id": "review", "label": "Review"},
    {"id": "tests", "label": "UI"},
)
WORKBENCH_VIEWS: tuple[dict[str, object], ...] = (
    {"id": "harnesses", "label": "Harnesses", "group": "main", "renderer": "harnesses"},
    {"id": "links", "label": "Links", "group": "main", "renderer": "links"},
    {"id": "datamodels", "label": "Data: Models and framework tests", "group": "data", "renderer": "models"},
    {"id": "docs", "label": "Docs", "group": "reference", "renderer": "docs"},
    {"id": "enginesllm", "label": "Engines: LLM", "group": "data", "renderer": "llmengines"},
    {"id": "enginesother", "label": "Engines: Other", "group": "data", "renderer": "otherengines"},
    {"id": "evidence", "label": "Evidence", "group": "data", "renderer": "evidence"},
    {"id": "taxonomy", "label": "Taxonomy", "group": "reference", "renderer": "taxonomy"},
    {"id": "review", "label": "Review", "group": "review", "renderer": "review"},
    *sorted(
        [*speech_views.workbench_views(), {"id": "images", "label": "Images", "group": "tests", "renderer": "images"}],
        key=lambda row: str(row["label"]).casefold(),
    ),
)
HEADER_SLIDERS: tuple[dict[str, str], ...] = (
    {"id": "subusage", "label": "Usage: Sub"},
    {
        "id": "model-settings",
        "label": speech_views.page("settings").label,
        "route_key": speech_views.page("settings").workbench_id,
    },
    {"id": "memory", "label": "Memory"},
)
MEASUREMENT_SECTIONS: tuple[dict[str, str], ...] = (
    {"id": "default_framework_default_model", "label": "Defaults: Framework and model"},
    {"id": "default_framework_other_model", "label": "Defaults: Framework, other model"},
    {"id": "other_framework_default_model", "label": "Defaults: Model, other framework"},
    {"id": "no_defaults", "label": "Defaults: None"},
)
MODEL_GROUPS: tuple[dict[str, object], ...] = (
    *(
        {"id": stage, "title": f"Models: {STAGE_TITLES[stage]}", "media_columns": stage in {"image", "videogen"}}
        for stage in STAGES
    ),
    {"id": "modifiers", "title": "Models: Modifiers and helpers", "media_columns": False},
)


def _catalog_model_choice(label: str) -> dict[str, object]:
    row = next((item for item in model_cfg.MODELS if item.label == label), None)
    name = row.path.stem if row is not None else label.rsplit("/", 1)[-1]
    return {"id": name, "label": name, "available": bool(row and row.path.is_file())}


def _moe_coding_models() -> list[dict[str, object]]:
    name = coding_clients.POLYSTRATA_MODEL_NAME
    row = next((item for item in model_cfg.MODELS if item.path.stem.casefold() == name.casefold()), None)
    label = row.path.stem if row is not None else name
    return [{"id": name, "label": label, "available": bool(row and row.path.is_file())}]


def _image_defaults() -> dict[str, dict[str, object]]:
    """Every sd.cpp profile gets its effective generation defaults."""
    request = speech_cfg.SDCPP_REQUEST_DEFAULTS
    rows: dict[str, dict[str, object]] = {}
    for name in base_cfg.SDCPP_PROFILES:
        args = base_cfg.SDCPP_MODEL_ARGS.get(name, {})
        rows[name] = {
            "width": request["width"],
            "height": request["height"],
            "steps": args.get("steps", request["steps"]),
            "cfg": args.get("cfg-scale", request["cfg_scale"]),
            "clip_skip": request["clip_skip"],
            "seed": request["seed"],
        }
    return rows


def _dense_coding_models() -> list[dict[str, object]]:
    labels = sorted(
        {profile.model for profile in llamacpp_profiles.LLAMACPP_PROFILES.values() if profile.dense}, key=str.casefold
    )
    return [_catalog_model_choice(label) for label in labels]


def _framework_options(models: Sequence[Mapping[str, object]], fallback: int = 1) -> int:
    frameworks = {str(row["framework"]) for row in models if row.get("framework")}
    return len(frameworks) if frameworks else fallback


def _choice_frameworks(choices: Sequence[tuple[str, str, str]]) -> int:
    return len({str(runtime) for _key, _label, runtime in choices})


def _multilingual_rows() -> list[dict[str, object]]:
    asr_models = [
        {
            "id": str(row["id"]),
            "label": str(row["label"]),
            "framework": str(row["framework"]),
            "available": bool(row["available"]),
        }
        for row in practice_asr.asr_options()
    ]
    tts_models = [
        {"id": str(row["id"]), "label": str(row["label"]), "available": bool(row["available"])}
        for row in practice_models.tts_models()
        if model_cfg.get(str(row["catalog_id"])).category == "tts-multilingual"
    ]
    llm_models = [
        {"id": model.label, "label": model.label.rsplit("/", 1)[-1], "available": model.path.is_file()}
        for model in model_cfg.MODELS
        if model.category == "llm-multilingual"
    ]
    specs = (
        ("asr", "asr-multilingual", asr_models, profile_cfg.DEFAULT_ASR.value),
        ("llm", "llm-multilingual", llm_models, profile_cfg.DEFAULT_MULTILINGUAL_LLM),
        ("tts", "tts-multilingual", tts_models, profile_cfg.DEFAULT_MULTILINGUAL_TTS),
    )
    return sorted(
        [
            {
                "id": f"multilingual-{stage}",
                "stage": stage,
                "category": category,
                "title": model_cfg.category_label(category),
                "framework": DEFAULT_FRAMEWORKS[STAGE_CATEGORIES[stage]],
                "service_id": DEFAULT_FRAMEWORKS[STAGE_CATEGORIES[stage]],
                "listener_service": "asr" if stage == "asr" else DEFAULT_FRAMEWORKS[STAGE_CATEGORIES[stage]],
                "model": default if default in {item["id"] for item in models} else (models[0]["id"] if models else ""),
                "models": models,
                "framework_options": _framework_options(models),
                "mode": DEFAULT_MODE,
            }
            for stage, category, models, default in specs
        ],
        key=lambda row: str(row["title"]).casefold(),
    )


def _coding_rows() -> list[dict[str, object]]:
    moe_models = _moe_coding_models()
    dense_models = _dense_coding_models()
    rows: list[dict[str, object]] = [
        {
            "id": "llm-coding-dense",
            "category": "llm-coding-dense",
            "title": model_cfg.category_label("llm-coding-dense"),
            "framework": coding_clients.LLAMACPP_PROVIDER_ID,
            "service_id": coding_clients.LLAMACPP_PROVIDER_ID,
            "listener_service": coding_clients.LLAMACPP_PROVIDER_ID,
            "model": dense_models[0]["id"] if dense_models else "",
            "models": dense_models,
            "framework_options": _framework_options(dense_models),
            "mode": DEFAULT_MODE,
        },
        {
            "id": "llm-coding-moe",
            "category": "llm-coding-moe",
            "title": model_cfg.category_label("llm-coding-moe"),
            "framework": DEFAULT_FRAMEWORKS["llm-coding"],
            "service_id": DEFAULT_FRAMEWORKS["llm-coding"],
            "listener_service": DEFAULT_FRAMEWORKS["llm-coding"],
            "model": moe_models[0]["id"] if moe_models else "",
            "models": moe_models,
            "framework_options": _framework_options(moe_models),
            "mode": DEFAULT_MODE,
        },
    ]
    return sorted(rows, key=lambda row: str(row["title"]).casefold())


def _listener_rows() -> list[dict[str, object]]:
    title = framework_taxonomy.TOOL_LEAF_TITLES["chat-interfaces"]
    return [
        {
            "id": service_id,
            "title": title,
            "service_id": service_id,
            "listener_service": service_id,
            "framework": service_id,
            "model": "",
            "mode": "",
            "framework_options": 1,
            "model_state": "none",
        }
        for service_id in ("koboldcpp", "openwebui")
    ]


_metadata_cache: tuple[float, dict[str, Any]] | None = None
METADATA_TTL_S = 5.0


def ui_metadata() -> dict[str, Any]:
    """Backend-owned workbench labels, stage models, combinations and launch commands."""
    global _metadata_cache
    now = time.monotonic()
    if _metadata_cache is not None and now - _metadata_cache[0] < METADATA_TTL_S:
        return deepcopy(_metadata_cache[1])
    metadata = _build_metadata()
    _metadata_cache = (now, metadata)
    return deepcopy(metadata)


def _build_metadata() -> dict[str, Any]:
    stage_rows: list[dict[str, object]] = []
    asr_frameworks = _framework_options(practice_asr.asr_options())
    stage_frameworks = {
        "asr": asr_frameworks,
        "image": _choice_frameworks(profile_cfg.IMAGE_CHOICES),
        "videogen": _choice_frameworks(profile_cfg.VIDEO_CHOICES),
    }
    for stage in stages.STAGES:
        framework = DEFAULT_FRAMEWORKS[STAGE_CATEGORIES[stage]]
        listener_service = "asr" if stage == "asr" else framework
        row: dict[str, object] = {
            "id": stage,
            "category": STAGE_CATEGORIES[stage],
            "categories": list(STAGE_FAMILIES[stage]),
            "title": STAGE_TITLES[stage],
            "control": "select" if stage in SELECT_STAGES else "model",
            "framework": framework,
            "service_id": listener_service,
            "listener_service": listener_service,
            "framework_from_catalog": stage == "asr",
            "framework_options": stage_frameworks.get(stage, 1),
        }
        if stage == "image":
            row.update(model=base_cfg.SDCPP_SERVICE.model, view="images")
        elif stage == "videogen":
            row.update(model=profile_cfg.default_videogen_model(), view="videogen")
        stage_rows.append(row)
    return {
        "stages": stage_rows,
        "coding": _coding_rows(),
        "multilingual": _multilingual_rows(),
        "listeners": _listener_rows(),
        "combinations": sorted(stages.COMBINATIONS, key=str.casefold),
        "stage_modes": [{"id": mode, "title": MODE_TITLES[mode]} for mode in MODES],
        "default_mode": DEFAULT_MODE,
        "commands": {view: sorted(commands, key=str.casefold) for view, commands in VIEW_COMMANDS.items()},
        "measurement_sections": [dict(section) for section in MEASUREMENT_SECTIONS],
        "model_groups": [dict(group) for group in MODEL_GROUPS],
        "gateway_links": {stage: dict(link) for stage, link in GATEWAY_LINKS.items()},
        "image_models": sorted(base_cfg.SDCPP_PROFILES, key=str.casefold),
        "image_samplers": sorted(IMAGE_SAMPLERS, key=str.casefold),
        "image_defaults": _image_defaults(),
        "image_loras": (
            sorted(
                path.name
                for path in base_cfg.SDCPP_LORA_DIR.iterdir()
                if path.is_file() and path.suffix.lower() == ".safetensors"
            )
            if base_cfg.SDCPP_LORA_DIR.is_dir()
            else []
        ),
        "routes": dict(UI_ROUTES),
        "service_labels": {service_id: label for service_id, (label, _note) in SERVICE_PRESENTATION.items()},
        "views": [dict(row) for row in WORKBENCH_VIEWS],
        "view_groups": [dict(row) for row in WORKBENCH_VIEW_GROUPS],
        "header_sliders": [dict(row) for row in HEADER_SLIDERS],
        "default_view": "links",
        "memory_unit": memory_units.memory_unit().value,
        "memory_units": [unit.value for unit in memory_units.MemoryUnit],
        "links": ui_links(),
        "nonlocal_providers": sorted(
            [
                {"id": provider.provider, "label": provider.label}
                for provider in coding_clients.NONLOCAL_PROVIDERS.values()
            ],
            key=lambda row: (row["label"].casefold(), row["id"].casefold()),
        ),
    }
