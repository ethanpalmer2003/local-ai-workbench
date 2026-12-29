"""Allowlisted local chat GGUF choices. Never accept a browser-supplied file path."""

from pathlib import Path

from scripts.config import launcher_profiles as profile_cfg
from scripts.config.models import api as models


def _default_id(profile: profile_cfg.SpeechWorkflowDefaults | None = None) -> str:
    return (profile_cfg.LANGUAGE_PRACTICE if profile is None else profile).llm_model


def catalog():
    rows = [
        {
            "id": row.label,
            "label": row.path.stem,
            "available": row.path.is_file(),
            "reason": "" if row.path.is_file() else "Model file is not installed",
        }
        for row in models.MODELS
        if row.category in models.CHAT_CATEGORIES
    ]
    return sorted(rows, key=lambda row: str(row["label"]).casefold())


def path(model_id: str | None = None) -> Path:
    key = model_id or _default_id()
    if not any(row["id"] == key for row in catalog()):
        raise ValueError("Unknown chat model; choose a registered llama.cpp GGUF")
    return models.path(key)
