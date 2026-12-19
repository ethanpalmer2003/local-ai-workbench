"""Practice language intersection across the selected ASR, TTS and LLM models."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.config import launcher_profiles as profile_cfg
from scripts.config.models import api as models
from scripts.config.models import model_languages
from scripts.launchers.speech.asr import selector
from scripts.launchers.speech.asr.shared import practice_models

_LLM_LANGUAGE_SUMMARY = {
    "llamacpp/gemma-4-E4B-it-IQ4_XS": {
        "model": "Gemma 4 E4B",
        "languages": None,
        "notes": "35+ languages supported out of the box, pre-trained on 140+ languages.",
    }
}


@dataclass(frozen=True)
class CapabilitySources:
    catalog: Mapping[str, Any] | None = None
    model_path: Path | None = None
    registry: Sequence[Any] | None = None
    profiles: Sequence[Mapping[str, Any]] | None = None
    tts_rows: Sequence[Mapping[str, Any]] | None = None
    summaries: Mapping[str, Mapping[str, Any]] | None = None


def _llm_entry(model_id: str, summaries: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    table = _LLM_LANGUAGE_SUMMARY if summaries is None else summaries
    row = table.get(model_id)
    if row is None:
        return {"model": model_id, "languages": None, "notes": "LLM language coverage not listed."}
    return {"model": row["model"], "languages": row["languages"], "notes": row["notes"]}


def capabilities(
    engine, tts_id: str | None = None, llm_id: str | None = None, *, sources: CapabilitySources | None = None
) -> dict[str, Any]:
    active = CapabilitySources() if sources is None else sources
    catalog = model_languages.read_catalog() if active.catalog is None else active.catalog
    names = catalog["language_names"]
    if active.model_path is not None:
        path: Path | None = active.model_path.resolve()
    else:
        try:
            path = selector.model(engine).resolve()
        except KeyError:
            path = None
    registry = models.MODELS if active.registry is None else active.registry
    ids = {model.label for model in registry if model.path.resolve() == path}
    entries = [entry for entry in catalog["models"] if ids & set(entry["model_ids"]) and "asr" in entry["tasks"]]
    entry = entries[0] if entries else None
    supported = entry["languages"] if entry else None
    ready = set(supported or [])
    tiers = entry.get("coverage_tiers", {}) if entry else {}
    if tiers:
        ready = {
            locale.split("-")[0] for tier in ("transcription_ready", "broad_coverage") for locale in tiers.get(tier, [])
        }
        if "nb" in ready:
            ready.add("no")
    selected_tts_id = tts_id or practice_models.tts_id()
    profiles = practice_models.language_profiles(selected_tts_id) if active.profiles is None else active.profiles
    tts_rows = practice_models.tts_models() if active.tts_rows is None else active.tts_rows
    selected_tts = next(row for row in tts_rows if row["id"] == selected_tts_id)
    llm_id = llm_id or practice_models.active_llm_id or profile_cfg.LANGUAGE_PRACTICE.llm_model
    llm = _llm_entry(llm_id, active.summaries)
    llm_codes = set(llm.get("languages") or [])
    common = []
    for profile in profiles:
        if (profile["code"] in ready or supported is None) and (not llm_codes or profile["code"] in llm_codes):
            label = names.get(profile["code"], profile["code"]).title()
            if profile["locale"] in ("en-us", "en-gb"):
                label += " (UK)" if profile["locale"] == "en-gb" else " (US)"
            common.append(
                {**profile, "label": label, "asr_language": profile["code"] if supported is not None else "auto"}
            )

    def describe(codes):
        return [{"code": code, "name": names.get(code, code).title()} for code in codes or []]

    def default_entry(label: str, fallback: str) -> dict[str, Any]:
        entry = next((row for row in catalog["models"] if label and label in set(row.get("model_ids") or [])), None)
        codes = entry.get("languages") if entry else None
        return {
            "model": str(entry.get("name") or fallback) if entry else fallback,
            "languages": describe(practice_models.ordered_languages(sorted(codes))) if codes else None,
            "notes": str(entry.get("notes") or "") if entry else "",
        }

    asr_languages = practice_models.ordered_languages(sorted(supported)) if supported else supported
    asr = {
        "model": entry["name"] if entry else path.name if path else engine.value,
        "languages": describe(asr_languages),
        "coverage_known": supported is not None,
        "ready_languages": practice_models.ordered_languages(sorted(ready)),
        "coverage_tiers": tiers,
        "notes": entry["notes"] if entry else "Complete coverage not verified.",
    }
    selected = {
        "asr": {"model": asr["model"], "languages": asr["languages"], "notes": asr["notes"]},
        "tts": default_entry(str(selected_tts.get("catalog_id") or selected_tts_id), selected_tts["label"]),
        "llm": llm,
    }

    return {
        "asr": asr,
        "tts": {
            "model": selected_tts["label"],
            "languages": describe(list(dict.fromkeys(row["code"] for row in profiles))),
            "profiles": profiles,
            "default_language": selected_tts["default_language"],
            "notes": "Voices/languages declared by installed model. Pronunciation quality is not validated by this "
            "list.",
        },
        "multilingual": selected,
        "common": common,
    }
