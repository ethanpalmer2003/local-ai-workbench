"""Practice model catalog and native TTS configuration. Paths remain catalog-owned."""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.models import api as models
from scripts.config.models import model_languages
from scripts.config.shared import speech_delivery
from scripts.config.speech.both.audiocpp import server as audio_config
from scripts.launchers.shared.media.text_processing import clean_speech_payload
from scripts.launchers.speech.both.audiocpp import audiocpp_catalog
from scripts.launchers.speech.both.audiocpp.audiocpp_proxy import transform

active_tts_id: str | None = None
active_llm_id: str | None = None
DEFAULT_PRACTICE_LANGUAGE = "fr"
_UNSET = object()


def tts_id(*, active: object = _UNSET, profile: profile_cfg.SpeechWorkflowDefaults | None = None) -> str:
    chosen = active_tts_id if active is _UNSET else active
    if isinstance(chosen, str) and chosen:
        return chosen
    return (profile_cfg.LANGUAGE_PRACTICE if profile is None else profile).tts_model


def _native_tts_specs() -> list[dict[str, Any]]:
    specs = audio_config.read()["models"]
    return [spec for spec in specs if spec.get("task") in {"tts", "clon"}]


def _catalog_model(native_spec: dict[str, Any]):
    exact = next(
        (model for model in models.MODELS if model.group == "speech/tts/audiocpp" and model.label == native_spec["id"]),
        None,
    )
    if exact:
        return exact
    configured_path = Path(native_spec["path"])
    return next(
        (
            model
            for model in models.MODELS
            if model.group == "speech/tts/audiocpp" and model.path.name == configured_path.name
        ),
        None,
    )


def tts_models(*, models_provider: Callable[[], list[dict[str, object]]] | None = None) -> list[dict[str, Any]]:
    """a selection screen separates the two: one group has a live arm, the other is reachable only by hand."""
    native_specs = _native_tts_specs()
    language_catalog = model_languages.read_catalog()["models"]
    rows: list[dict[str, Any]] = []
    labels = {
        speech_cfg.AudiocppModel.BREEZE_TTS.value: "Breeze TTS 2: voices",
        speech_cfg.AudiocppModel.BREEZE_DESIGN.value: "Breeze TTS 2: voice design",
        speech_cfg.AudiocppModel.FISH_DRAMA3_Q2.value: "Drama 3: heavy/offloaded",
        speech_cfg.AudiocppModel.SUPERTONIC_3.value: "Supertonic 3: 31 languages, preset voices",
        speech_cfg.AudiocppModel.KOKORO_MULTILINGUAL.value: "Kokoro: multilingual bundle",
    }
    for spec in native_specs:
        model = _catalog_model(spec)
        if model is None:
            continue
        rows.append(
            {
                "id": spec["id"],
                "catalog_id": model.label,
                "label": labels.get(spec["id"], model.label),
                "family": spec["family"],
                "native_id": spec["id"],
            }
        )
    voices = None
    for row in rows:
        spec = next((item for item in native_specs if item["id"] == row.get("native_id")), None)
        model = _catalog_model(spec) if spec is not None else None
        row["available"] = model is not None and model.path.is_file()
        row["reason"] = "" if row["available"] else "Model file is not installed"
        row["coverage"] = "tested" if row["catalog_id"] in speech_cfg.LIVE_TESTED_TTS_MODELS else "untested"
        language_entry = next((entry for entry in language_catalog if row["catalog_id"] in entry["model_ids"]), None)
        row["default_language"] = (
            language_entry.get("practice_default_language", DEFAULT_PRACTICE_LANGUAGE)
            if language_entry
            else DEFAULT_PRACTICE_LANGUAGE
        )

        if spec is not None:
            if voices is None:
                voices = audiocpp_catalog.configured_voices()
            row.update(audiocpp_catalog.voice_data(spec["id"], spec, voices, models_provider=models_provider))
    return sorted(rows, key=lambda row: (str(row["label"]).casefold(), str(row["id"]).casefold()))


def tts_spec(key: str | None = None) -> dict[str, Any]:
    key = key or tts_id()
    for spec in _native_tts_specs():
        model = _catalog_model(spec)
        if model is not None and (spec["id"] == key or model.label == key):
            value = dict(spec)
            value["path"] = str(model.path)
            return value
    raise KeyError(f"Unknown AudioCpp TTS model: {key}")


def ordered_languages(codes: list[str]) -> list[str]:
    """Target languages first, then the order the model declares. The sort is stable."""
    targets = profile_cfg.PRACTICE_LANGUAGES
    return sorted(codes, key=lambda code: targets.index(code) if code in targets else len(targets))


def language_profiles(key: str | None = None):
    selected = key or tts_id()
    spec = tts_spec(selected)
    catalog_model = _catalog_model(spec)
    catalog_id = catalog_model.label if catalog_model is not None else selected

    entry = next(entry for entry in model_languages.read_catalog()["models"] if catalog_id in entry["model_ids"])
    voice = speech_cfg.TTS_FAMILY_DEFAULT_VOICE.get(spec["family"], speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value)
    return [
        {"code": code, "locale": code, "voice": voice, "available": True, "unavailable_reason": ""}
        for code in ordered_languages(entry["languages"] or [])
    ]


def speech_body(
    payload: dict[str, object],
    *,
    spec: dict[str, Any] | None = None,
    values: dict[str, str] | None = None,
    model_id: str | None = None,
) -> dict[str, object]:
    """Preset voices live in request options. The language comes from the text, so no locale field."""
    resolved = tts_spec() if spec is None else spec
    plan = delivery_plan(spec=resolved, values=values, model_id=model_id)
    payload["model"] = resolved["id"]
    payload.setdefault("stream", plan["mode"] == "streaming")
    if payload["stream"] and "streaming" not in plan["supported"]:
        raise ValueError("Streaming is not supported by this TTS model")
    payload["response_format"] = "pcm" if payload["stream"] else "wav"
    if payload["stream"]:
        payload.setdefault("stream_format", "audio")
    else:
        payload.pop("stream_format", None)
    if resolved["family"] == "kokoro_tts":
        clean_speech_payload(payload, language=speech_cfg.KOKORO_TTS.language)
        payload.setdefault("voice", speech_cfg.KOKORO_TTS.voice)
        options = payload.setdefault("options", {})
        if not isinstance(options, dict):
            raise ValueError("Speech options must be an object")
        options.setdefault("language", speech_cfg.KOKORO_TTS.language)
        return payload

    if resolved["family"] == "supertonic":
        payload.pop("voice", None)
        options = payload.setdefault("options", {})
        if not isinstance(options, dict):
            raise ValueError("Speech options must be an object")
        options.setdefault("voice_id", speech_cfg.SUPERTONIC_TTS.voice)
    elif audiocpp_catalog.supports_clone(resolved["id"]) and not audiocpp_catalog.declares_voice_presets(
        resolved["id"]
    ):
        payload.setdefault("voice", speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value)
    else:
        payload.pop("voice", None)
    value = transform(payload)
    if value is None:
        raise ValueError("Speech input is empty after text cleanup")
    return value


def delivery_plan(
    *, spec: dict[str, Any] | None = None, values: dict[str, str] | None = None, model_id: str | None = None
) -> dict[str, Any]:
    resolved = tts_spec() if spec is None else spec
    service = replace(speech_cfg.AUDIOCPP_SERVICE, model=resolved["id"])
    preset = (
        speech_cfg.AUDIOCPP_PROXY_MODEL_PRESETS.get(speech_cfg.AudiocppModel(resolved["id"]))
        if resolved["id"] in speech_cfg.AUDIOCPP_PROXY_ACCEPTED_MODELS
        else None
    )
    streaming = resolved.get("mode") == "streaming" and (preset is None or preset.streaming_supported)
    key = tts_id() if model_id is None else model_id
    result = speech_delivery.resolve("tts", key, speech_delivery.tts_supported(streaming), values)
    result.update(audiocpp_catalog.streaming_defaults(service, resolved["id"]))
    return result


def speech_names_other_model(body: bytes | None) -> bool:
    """True when a speech request names a model other than the selected practice TTS model."""
    if not body:
        return False
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        return False
    if not isinstance(payload, dict):
        return False
    if payload.get("_comparison") is True:
        return True
    model = payload.get("model")
    return bool(model) and model != tts_spec()["id"]
