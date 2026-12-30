"""Static workbench metadata served by /api/ui: labels, stage models, routes and launch commands."""

from collections.abc import Mapping, Sequence
from typing import Any, TypedDict

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.llamacpp import profiles as llamacpp_profiles
from scripts.config.models import api as model_cfg
from scripts.config.shared import memory_units
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.launchers.shared.log_evidence import EVIDENCE_AREAS
from scripts.launchers.shared.services.service_lifecycle import (
    DEFAULT_MODE,
    MODE_TITLES,
    MODES,
    SELECT_STAGES,
    STAGE_CATEGORIES,
)
from scripts.launchers.speech.asr.shared import practice_asr, practice_models, stages
from scripts.launchers.workbench.endpoints import SERVICE_ENDPOINTS, gateway_href
from scripts.launchers.workbench.ui_links import SERVICE_PRESENTATION, UI_ROUTES, ui_links


class EvidenceFilterOption(TypedDict):
    id: str
    label: str
    source: str


class EvidenceFilterGroup(TypedDict):
    id: str
    label: str
    defaults: list[str]
    empty: str
    options: tuple[EvidenceFilterOption, ...]


IMAGE_SAMPLERS = ("euler_a", "euler", "heun", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_3m_sde", "uni_pc", "lcm")
SERVICE_BATS: dict[str, str] = {
    service_id: endpoint.launch for service_id, endpoint in SERVICE_ENDPOINTS.items() if endpoint.launch
}
BENCHMARK_BATS = (
    "bat/windows/benchmarks/benchmark_framework_compare.bat",
    "bat/windows/benchmarks/benchmark_coding_agent.bat",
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
    {"id": "tests", "label": "Static"},
)
WORKBENCH_VIEWS: tuple[dict[str, object], ...] = (
    {"id": "harnesses", "label": "Harnesses", "group": "main"},
    {"id": "links", "label": "Links", "group": "main"},
    {"id": "data", "label": "Data", "group": "data"},
    {"id": "docs", "label": "Docs", "group": "data"},
    {"id": "evidence", "label": "Evidence", "group": "data"},
    {"id": "models", "label": "Models", "group": "data"},
    {"id": "review", "label": "Review", "group": "data"},
    {"id": "subusage", "label": "Sub usage", "group": "data", "topbar": True},
    {"id": "comparison", "label": "Comparison", "group": "tests"},
    {"id": "fullstacktest", "label": "Full stack test", "group": "tests"},
    {"id": "images", "label": "Images", "group": "tests"},
    {"id": "practice", "label": "Practice", "group": "tests"},
)
EVIDENCE_FILTERS: tuple[EvidenceFilterGroup, ...] = (
    {
        "id": "content",
        "label": "Content type",
        "defaults": ["benchmarks", "tests", "logs"],
        "empty": "none",
        "options": (
            {"id": "benchmarks", "label": "Benchmarks", "source": "runs"},
            {"id": "logs", "label": "Logs", "source": "logs"},
            {"id": "tests", "label": "Tests", "source": "runs"},
        ),
    },
    {
        "id": "area",
        "label": "Area",
        "defaults": [],
        "empty": "all",
        "options": tuple({"id": area_id, "label": label, "source": "all"} for area_id, label, _ in EVIDENCE_AREAS),
    },
    {
        "id": "media",
        "label": "Media type",
        "defaults": [],
        "empty": "all",
        "options": (
            {"id": "images", "label": "Images", "source": "runs"},
            {"id": "videogen", "label": "Videos", "source": "runs"},
        ),
    },
)
MEASUREMENT_SECTIONS: tuple[dict[str, str], ...] = (
    {"id": "default_framework_default_model", "label": "Default frameworks, default models"},
    {"id": "default_framework_other_model", "label": "Default frameworks, non-default models"},
    {"id": "other_framework_default_model", "label": "Default models, non-default frameworks"},
    {"id": "no_defaults", "label": "No defaults"},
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


def _dense_coding_models() -> list[dict[str, object]]:
    labels = sorted(
        {profile.model for profile in llamacpp_profiles.LLAMACPP_PROFILES.values() if profile.dense}, key=str.casefold
    )
    return [_catalog_model_choice(label) for label in labels]


def _framework_options(models: Sequence[Mapping[str, object]], fallback: int = 1) -> int:
    frameworks = {str(row["framework"]) for row in models if row.get("framework")}
    return len(frameworks) if frameworks else fallback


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
    return sorted(
        [
            {
                "id": "koboldcpp",
                "title": SERVICE_PRESENTATION["koboldcpp"][0],
                "service_id": "koboldcpp",
                "listener_service": "koboldcpp",
                "framework": "koboldcpp",
                "model": "",
                "mode": "",
                "framework_options": 1,
                "model_state": "none",
            }
        ],
        key=lambda row: str(row["title"]).casefold(),
    )


def ui_metadata() -> dict[str, Any]:
    """Backend-owned workbench labels, stage models, combinations and launch commands."""
    stage_rows: list[dict[str, object]] = []
    asr_frameworks = _framework_options(practice_asr.asr_options())
    for stage in stages.STAGES:
        framework = DEFAULT_FRAMEWORKS[STAGE_CATEGORIES[stage]]
        listener_service = "asr" if stage == "asr" else framework
        row: dict[str, object] = {
            "id": stage,
            "category": STAGE_CATEGORIES[stage],
            "title": model_cfg.category_label(STAGE_CATEGORIES[stage]),
            "control": "select" if stage in SELECT_STAGES else "model",
            "framework": framework,
            "service_id": listener_service,
            "listener_service": listener_service,
            "framework_from_catalog": stage == "asr",
            "framework_options": asr_frameworks if stage == "asr" else 1,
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
        "evidence_filters": [
            {
                **{key: value for key, value in group.items() if key != "options"},
                "options": [dict(option) for option in group["options"]],
            }
            for group in EVIDENCE_FILTERS
        ],
        "evidence_path_prefixes": [
            path.relative_to(project_cfg.BASE_DIR).as_posix() + "/"
            for path in (
                project_cfg.GENERATED_DIR,
                project_cfg.LOGS_DIR,
                project_cfg.TEST_OUTPUT_DIR,
                project_cfg.BENCHMARK_OUTPUT_DIR,
            )
        ],
        "gateway_links": {stage: dict(link) for stage, link in GATEWAY_LINKS.items()},
        "image_models": sorted(base_cfg.SDCPP_PROFILES, key=str.casefold),
        "image_samplers": sorted(IMAGE_SAMPLERS, key=str.casefold),
        "image_defaults": {
            name: {
                key: value
                for key, value in (("steps", args.get("steps")), ("cfg", args.get("cfg-scale")))
                if value is not None
            }
            for name, args in base_cfg.SDCPP_MODEL_ARGS.items()
            if "steps" in args or "cfg-scale" in args
        },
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
