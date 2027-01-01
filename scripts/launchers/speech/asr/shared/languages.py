"""Practice language union across the multilingual ASR, TTS and LLM defaults."""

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
    "llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf": {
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


def _ready_codes(row: dict[str, Any] | None) -> set[str]:
    if row is None:
        return set()
    codes = set(row.get("languages") or [])
    tiers = row.get("coverage_tiers", {})
    if tiers:
        codes = {
            locale.split("-")[0] for tier in ("transcription_ready", "broad_coverage") for locale in tiers.get(tier, [])
        }
        if "nb" in codes:
            codes.add("no")
    return codes


def _asr_entry(catalog: Mapping[str, Any], registry: Sequence[Any], path: Path | None) -> dict[str, Any] | None:
    ids = {model.label for model in registry if path is not None and model.path.resolve() == path}
    entries = [entry for entry in catalog["models"] if ids & set(entry["model_ids"]) and "asr" in entry["tasks"]]
    return entries[0] if entries else None


def _union_common(
    names: Mapping[str, Any],
    multi_profiles: Sequence[Mapping[str, Any]],
    multi_supported: Sequence[str] | None,
    multi_ready: set[str],
) -> list[dict[str, Any]]:
    tts_codes = [profile["code"] for profile in multi_profiles]
    asr_only = [code for code in (multi_supported or []) if code in multi_ready and code not in tts_codes]
    union_codes = practice_models.ordered_languages(tts_codes + asr_only)
    by_code = {profile["code"]: profile for profile in multi_profiles}
    default_voice = multi_profiles[0]["voice"] if multi_profiles else ""
    common = []
    for code in union_codes:
        profile = by_code.get(code) or {
            "code": code,
            "locale": code,
            "voice": default_voice,
            "available": True,
            "unavailable_reason": "",
        }
        label = str(names.get(code, code)).title()
        if profile["locale"] in ("en-us", "en-gb"):
            label += " (UK)" if profile["locale"] == "en-gb" else " (US)"
        common.append(
            {
                **profile,
                "label": label,
                "asr_language": code if multi_supported is not None and code in multi_supported else "auto",
            }
        )
    return common


def _seams_injected(active: CapabilitySources) -> bool:
    return active.model_path is not None or active.catalog is not None or active.registry is not None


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
    entry = _asr_entry(catalog, registry, path)
    supported = entry["languages"] if entry else None
    ready = _ready_codes(entry)
    tiers = entry.get("coverage_tiers", {}) if entry else {}
    selected_tts_id = tts_id or practice_models.tts_id()
    profiles = practice_models.language_profiles(selected_tts_id) if active.profiles is None else active.profiles
    tts_rows = practice_models.tts_models() if active.tts_rows is None else active.tts_rows
    selected_tts = next(row for row in tts_rows if row["id"] == selected_tts_id)
    llm_id = llm_id or practice_models.active_llm_id or profile_cfg.LANGUAGE_PRACTICE.llm_model
    llm = _llm_entry(llm_id, active.summaries)
    seams_injected = _seams_injected(active)
    if seams_injected:
        multi_entry = entry
    else:
        try:
            multi_path: Path | None = selector.model(profile_cfg.DEFAULT_ASR).resolve()
        except KeyError:
            multi_path = None
        multi_entry = _asr_entry(catalog, registry, multi_path)
    multi_supported = multi_entry["languages"] if multi_entry else None
    multi_profiles = (
        profiles
        if active.profiles is not None
        else practice_models.language_profiles(profile_cfg.DEFAULT_MULTILINGUAL_TTS)
    )
    common = _union_common(names, multi_profiles, multi_supported, _ready_codes(multi_entry))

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
    multi_tts_row = next((row for row in tts_rows if row["id"] == profile_cfg.DEFAULT_MULTILINGUAL_TTS), None)
    multi_tts = (
        default_entry(str(selected_tts.get("catalog_id") or selected_tts_id), selected_tts["label"])
        if active.tts_rows is not None
        else default_entry(
            profile_cfg.DEFAULT_MULTILINGUAL_TTS,
            multi_tts_row["label"] if multi_tts_row else profile_cfg.DEFAULT_MULTILINGUAL_TTS,
        )
    )
    selected = {
        "asr": {
            "model": multi_entry["name"] if multi_entry else asr["model"],
            "languages": describe(practice_models.ordered_languages(sorted(multi_supported)))
            if multi_supported
            else None,
            "notes": multi_entry["notes"] if multi_entry else asr["notes"],
        },
        "tts": multi_tts,
        "llm": llm
        if active.summaries is not None
        else _llm_entry(profile_cfg.DEFAULT_MULTILINGUAL_LLM, active.summaries),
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
