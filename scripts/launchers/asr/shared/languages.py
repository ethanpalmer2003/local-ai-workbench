"""Practice language intersection: exact selected ASR checkpoint and installed speech spec."""

from typing import Any

from scripts.config import launcher_profiles as profile_cfg
from scripts.config.models import api as models
from scripts.config.models import model_languages
from scripts.launchers.asr import selector
from scripts.launchers.asr.shared import practice_models

_LLM_LANGUAGE_SUMMARY = {
    "llamacpp/gemma-4-E4B-it-IQ4_XS": (
        "Gemma 4 E4B",
        "35+ languages supported out of the box, pre-trained on 140+ languages.",
    )
}


def _llm_entry(model_id: str) -> dict[str, Any]:
    name, notes = _LLM_LANGUAGE_SUMMARY.get(model_id, (model_id, "LLM language coverage not listed."))
    return {"model": name, "languages": None, "notes": notes}


def capabilities(engine) -> dict[str, Any]:
    catalog = model_languages.read_catalog()
    names = catalog["language_names"]
    try:
        path = selector.model(engine).resolve()
    except KeyError:
        path = None
    ids = {model.label for model in models.MODELS if model.path.resolve() == path}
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
    profiles = practice_models.language_profiles()
    selected_tts = next(row for row in practice_models.tts_models() if row["id"] == practice_models.tts_id())
    common = []
    for profile in profiles:
        if profile["code"] in ready or supported is None:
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

    default_asr = profile_cfg.LANGUAGE_PRACTICE.asr_engine or profile_cfg.DEFAULT_ASR
    try:
        default_asr_path = selector.model(default_asr).resolve()
        default_asr_label = next(
            (model.label for model in models.MODELS if model.path.resolve() == default_asr_path), ""
        )
    except KeyError:
        default_asr_label = ""
    multilingual = {
        "asr": default_entry(default_asr_label, default_asr.value),
        "tts": default_entry(profile_cfg.LANGUAGE_PRACTICE.tts_model, profile_cfg.LANGUAGE_PRACTICE.tts_model),
        "llm": _llm_entry(profile_cfg.LANGUAGE_PRACTICE.llm_model),
    }

    return {
        "asr": {
            "model": entry["name"] if entry else path.name if path else engine.value,
            "languages": describe(practice_models.ordered_languages(sorted(supported)) if supported else supported),
            "coverage_known": supported is not None,
            "ready_languages": practice_models.ordered_languages(sorted(ready)),
            "coverage_tiers": tiers,
            "notes": entry["notes"] if entry else "Complete coverage not verified.",
        },
        "tts": {
            "model": selected_tts["label"],
            "languages": describe(list(dict.fromkeys(row["code"] for row in profiles))),
            "profiles": profiles,
            "default_language": selected_tts["default_language"],
            "notes": "Voices/languages declared by installed model. Pronunciation quality is not validated by this "
            "list.",
        },
        "multilingual": multilingual,
        "common": common,
    }
