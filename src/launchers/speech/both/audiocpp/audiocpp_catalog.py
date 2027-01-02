"""Configured audio models and locally usable clone references.

audio.cpp accepts these spellings even though the packaged spec names only the canonical one,
  so a client key here is not a request the server would refuse

Which built reference a clone uses when several exist: the 30 s cap first, because it keeps the
  longest clean take inside Breeze's reference budget, then the 30 s floor build, then the rest
"""

import json
import os
import time
import wave
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import Any, TypedDict

from src.config import launcher_base as base_cfg
from src.config import launcher_profiles as profile_cfg
from src.config import launcher_speech as speech_cfg
from src.config.models import api as model_cfg
from src.config.models.gguf_metadata import read_metadata
from src.config.shared import speech_views
from src.config.speech.both.audiocpp import server as audio_cfg
from src.launchers.speech.both.audiocpp import tts_text_processing

Payload = dict[str, object]
ModelSpec = dict[str, Any]
REQUEST_OPTION_ALIASES = {"instruction": "instruct"}

type CloneVoices = Sequence[str]
type VoiceScan = Callable[[Path], tuple[dict[str, Path], dict[str, list[Path]]]]


class ComparisonSelectionError(ValueError):
    """A batch selection cannot be honored without substituting another model or voice."""


@lru_cache(maxsize=16)
def _packaged_defaults(path: Path, modified_ns: int, size: int) -> dict[str, object]:
    spec = json.loads(read_metadata(path).get("audiocpp.model_spec.json", "{}"))
    if not isinstance(spec, dict):
        raise ValueError("Expected a JSON object")
    return {
        group: {entry["name"]: entry["default"] for entry in entries if "default" in entry}
        for group, entries in spec.get("options", {}).items()
    }


def streaming_defaults(
    service: speech_cfg.AudiocppStartupRequestServiceSettings,
    model: str | None = None,
    *,
    config_path: Path | None = None,
) -> dict[str, object]:
    selected = model or service.model
    streaming = asdict(service.streaming)
    server = server_request_defaults(selected, config_path=config_path)
    preset = (
        speech_cfg.AUDIOCPP_PROXY_MODEL_PRESETS.get(speech_cfg.AudiocppModel(selected))
        if selected in speech_cfg.AUDIOCPP_PROXY_ACCEPTED_MODELS
        else None
    )
    for key in ("stream_frames_per_event", "stream_lookahead_margin", "stream_chunk_policy"):
        if streaming[key] is None:
            streaming[key] = server.get(key)
    if selected in speech_cfg.AUDIOCPP_PROXY_ACCEPTED_MODELS:
        if preset and preset.pcm_sample_rate is not None:
            streaming["pcm_sample_rate"] = preset.pcm_sample_rate
        if preset and preset.playback_buffer_ms is not None:
            streaming["playback_buffer_ms"] = preset.playback_buffer_ms
    return streaming


def _streaming_default_sources(
    service: speech_cfg.AudiocppStartupRequestServiceSettings,
    model: str | None = None,
    *,
    config_path: Path | None = None,
) -> dict[str, str]:
    selected = model or service.model
    server = server_request_defaults(selected, config_path=config_path)
    sources: dict[str, str] = {}
    for key in ("stream_frames_per_event", "stream_lookahead_margin", "stream_chunk_policy"):
        if getattr(service.streaming, key) is not None:
            sources[key] = "Launcher"
        elif key in server:
            sources[key] = "Server config"
    return sources


def _server_config_path(config_path: Path | None = None) -> Path:
    return Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"]) if config_path is None else config_path


def server_request_defaults(model: str, *, config_path: Path | None = None) -> dict[str, object]:
    return audio_cfg.request_defaults(model, path=config_path)


def _configured_spec(model: str, *, config_path: Path | None = None) -> dict[str, Any] | None:
    """The server config's entry for one model, or None when it is not configured."""
    return audio_cfg.model_entry(model, path=config_path)


def declares_voice_presets(model: str) -> bool:
    """Whether the model speaks its own named voices instead of a cloned reference."""
    spec = _configured_spec(model)
    return bool(spec) and _declares_voice_presets(spec)


def default_voice_for(model: str) -> str:
    """The voice a request for this model gets when it names none."""
    return _model_default_voice(model, _configured_spec(model))


VOICE_SCAN_TTL_S = 30.0
_voice_scan_cache: dict[Path, tuple[float, dict[str, Path], dict[str, list[Path]]]] = {}


def _voice_scan(root: Path) -> tuple[dict[str, Path], dict[str, list[Path]]]:
    """One walk of the voice tree for reference picks and per-folder built clips."""
    if not root.is_dir():
        return {}, {}
    matches: dict[str, list[Path]] = defaultdict(list)
    folders: dict[str, list[Path]] = defaultdict(list)
    for directory, _, filenames in os.walk(root):
        folder = Path(directory)
        parts = folder.relative_to(root).parts
        for name in filenames:
            if not name.lower().endswith(".wav"):
                continue
            wav = folder / name
            for part in (item.lower() for item in parts):
                if name.startswith(f"{part}_"):
                    matches[part].append(wav)
            if parts:
                folders[parts[0].lower()].append(wav)
            if len(parts) > 1:
                folders[parts[1].lower()].append(wav)
    refs = {voice: _pick_reference(sorted(paths)) for voice, paths in matches.items()}
    return refs, folders


def _cached_voice_scan(root: Path) -> tuple[dict[str, Path], dict[str, list[Path]]]:
    """Coalesce voice-tree walks across page endpoints without hiding new clips for long."""
    now = time.monotonic()
    hit = _voice_scan_cache.get(root)
    if hit is not None and now - hit[0] < VOICE_SCAN_TTL_S:
        return hit[1], hit[2]
    found, folders = _voice_scan(root)
    _voice_scan_cache[root] = (now, found, folders)
    return found, folders


def _variant_seconds(files: list[Path], voice_name: str) -> dict[str, float]:
    prefix = f"{voice_name}_"
    return {wav.stem[len(voice_name) + 1 :]: _wav_seconds(wav) for wav in files if wav.stem.startswith(prefix)}


def configured_voices(
    *, clone_voices: CloneVoices | None = None, scan: VoiceScan | None = None, root: Path | None = None
) -> list[dict[str, object]]:
    """One walk of the voice tree for every configured voice. Each row names its built clips.

    `variants` is every reference built for that voice and `default_variant` is the one a clone
    actually uses, so a comparison can show the default rather than guess it.
    """
    selected_root = Path(speech_cfg.AUDIOCPP_INPUT_DIR) if root is None else root
    if scan is None and root is None:
        found, folders = _cached_voice_scan(selected_root)
    else:
        scan_fn = _voice_scan if scan is None else scan
        found, folders = scan_fn(selected_root)
    voices = speech_cfg.AUDIOCPP_PROXY_CLONE_VOICES if clone_voices is None else clone_voices
    rows: list[dict[str, object]] = []
    for voice in voices:
        reference = found.get(voice.lower())
        seconds = _variant_seconds(folders.get(voice.lower(), []), voice) if reference is not None else {}
        rows.append(
            {
                "id": voice,
                "available": reference is not None,
                "variants": sorted(seconds),
                "variant_seconds": seconds,
                "default_variant": reference.stem[len(voice) + 1 :] if reference is not None else "",
            }
        )
    return rows


def _breeze_defaults() -> tuple[dict[str, object], str]:
    """Breeze's configured guidance and instruction defaults, and the last tone this process applied.

    The last tone is not a default: it is what the previous request inherited, so the page shows it as a
    note rather than filling it in, and a configured empty instruction stays empty.
    """
    tones = tts_text_processing.BREEZE_TONES
    inherited = tts_text_processing.tone_state.last if tones.tags_enabled else None
    return {"guidance_scale": tones.guidance_scale, "instruction": tones.default_instruction}, inherited or ""


def runtime_defaults(
    service: speech_cfg.AudiocppStartupRequestServiceSettings,
    model: str | None = None,
    specs: list[ModelSpec] | None = None,
    *,
    config_path: Path | None = None,
) -> dict[str, object]:
    """an option the model does not declare is dropped by the proxy, so the page must not offer it.

    the page's practice view starts on the language-practice voice. The test view starts on this
      proxy's own service model, so Breeze stays one route away
    """
    selected = model or service.model
    source = _server_config_path(config_path)
    selected_specs: list[dict[str, Any]] = audio_cfg.read(source)["models"] if specs is None else specs
    spec = next((entry for entry in selected_specs if entry["id"] == selected), None)
    packaged: dict[str, object] = {}
    if spec:
        path = Path(spec["path"])
        if not path.is_absolute():
            path = source.parent / path
        if path.is_file() and path.suffix.lower() == ".gguf":
            stat = path.stat()
            packaged = _packaged_defaults(path, stat.st_mtime_ns, stat.st_size)
    proxy: dict[str, object] = {}
    inherited_tone = ""
    streaming = streaming_defaults(service, selected, config_path=config_path)
    playback_buffer_source = "Launcher"
    preset = (
        speech_cfg.AUDIOCPP_PROXY_MODEL_PRESETS.get(speech_cfg.AudiocppModel(selected))
        if selected in speech_cfg.AUDIOCPP_PROXY_ACCEPTED_MODELS
        else None
    )
    if preset and preset.playback_buffer_ms is not None:
        playback_buffer_source = "Model preset"
    if selected in speech_cfg.BREEZE_MODELS:
        proxy, inherited_tone = _breeze_defaults()
    voices = voice_data(selected, spec)
    accepted = accepted_request_options(selected)
    instruction_option = preset.instruction_option if preset else "instruction"
    if instruction_option and instruction_option not in accepted:
        instruction_option = None
    return {
        "streaming_enabled": (
            (selected == service.model and service.streaming_enabled) or bool(spec and spec.get("mode") == "streaming")
        )
        and (preset.streaming_supported if preset else True),
        "streaming_supported": preset.streaming_supported if preset else True,
        "streaming": streaming,
        "streaming_sources": _streaming_default_sources(service, selected, config_path=config_path),
        "playback_buffer_source": playback_buffer_source,
        "playback_note": preset.playback_note if preset else "",
        "practice_url": f"http://127.0.0.1:{base_cfg.WORKBENCH.port}{speech_views.page('practice').route.rstrip('/')}",
        "model": service.model,
        "voice": voices.get("default_voice") or (service.voice if voices.get("voice_mode") == "clone" else ""),
        "selected_model": selected,
        "model_identity": Path(spec["path"]).name if spec else selected,
        "instruction_option": instruction_option,
        "guidance_scale_option": "guidance_scale" if "guidance_scale" in accepted else None,
        "models": configured_models(config_path=config_path),
        **voices,
        "proxy_defaults": proxy,
        "inherited_tone": inherited_tone,
        "practice_model": profile_cfg.LANGUAGE_PRACTICE.tts_model,
        "model_preset_defaults": preset.request_options if preset else {},
        "packaged_defaults": packaged,
        "server_session_options": spec.get("session_options", {}) if spec else {},
        "server_request_defaults": spec.get("default_request_options", {}) if spec else {},
        "packaged_defaults_source": "Installed GGUF model metadata; runtime overrides may differ",
        "tone_settings": asdict(tts_text_processing.BREEZE_TONES),
        "text_cleanup": asdict(speech_cfg.SHARED_TTS_TEXT_CLEANUP),
    }


REFERENCE_VARIANTS = ("max30", "min30")


def _pick_reference(wavs: list[Path]) -> Path:
    """The reference a voice uses: a preferred variant when present, else the first by name."""
    for variant in REFERENCE_VARIANTS:
        for wav in wavs:
            if wav.stem.lower().endswith(f"_{variant}"):
                return wav
    return wavs[0]


def _voice_root(root: Path | None = None) -> Path:
    return Path(speech_cfg.AUDIOCPP_INPUT_DIR) if root is None else root


def _voice_variant_names(voice_name: str, root: Path | None = None) -> list[str]:
    """Every built reference variant for one voice, by the suffix after `<voice>_`."""
    return sorted(_voice_variant_seconds(voice_name, root))


def _voice_variant_seconds(voice_name: str, root: Path | None = None) -> dict[str, float]:
    """Each built reference variant and its length, which decides whether a small-context model can take it."""
    folder_root = _voice_root(root)
    _, folders = _cached_voice_scan(folder_root) if root is None else _voice_scan(folder_root)
    return _variant_seconds(folders.get(voice_name.lower(), []), voice_name)


def resolve_voice_ref(voice_name: str, variant: str | None = None, root: Path | None = None) -> tuple[str, str] | None:
    """Find a voice's generated WAVs and transcripts.

    - Find <voice>_*.wav inside a directory named for the voice, one or two levels below the input
      tree (e.g. <category>/<voice>/generated/), plus its matching .txt transcript
    - The search starts at the voice's own directory: the input tree also holds every model's
      assets, so walking all of it costs a directory scan per request
    - `variant` names one built reference (max30, min30, ...). Omitted keeps the configured pick.
    """
    root = _voice_root(root)
    folders = [d for d in (*root.glob("*"), *root.glob("*/*")) if d.is_dir() and d.name.lower() == voice_name]
    wavs = sorted(f for folder in folders for f in folder.rglob(f"{voice_name}_*.wav"))
    if variant:
        wavs = [wav for wav in wavs if wav.stem.lower() == f"{voice_name}_{variant}".lower()]
    if not wavs:
        return None
    wav = _pick_reference(wavs)
    txt = wav.with_suffix(".txt")
    reference_text = txt.read_text(encoding="utf-8").strip() if txt.is_file() else ""
    return str(wav), reference_text


def configured_models(
    *, config_path: Path | None = None, accepts_reference: Callable[[Path], bool] | None = None
) -> list[dict[str, object]]:
    """a reference-driven checkpoint clones. The light Ming checkpoint also speaks named voices.

      which `voice_data` reports as both, so the two capabilities are recorded separately.
    a checkpoint with a small context refuses a long reference. The launcher states its cap
    """
    source = _server_config_path(config_path)
    specs = audio_cfg.read(source)["models"]
    accepts = _accepts_reference if accepts_reference is None else accepts_reference
    models = []
    for spec in specs:
        if spec["id"] not in speech_cfg.AUDIOCPP_PROXY_ACCEPTED_MODELS:
            continue
        path = Path(spec["path"])
        if not path.is_absolute():
            path = source.parent / path
        models.append(
            {
                "id": spec["id"],
                "installed": path.is_file(),
                "clone": spec["id"] != speech_cfg.AudiocppModel.BREEZE_DESIGN.value and accepts(path),
                "reference_seconds_limit": speech_cfg.AUDIOCPP_MODEL_REFERENCE_LIMITS.get(spec["id"]),
            }
        )
    return models


def _wav_seconds(path: Path) -> float:
    """A WAV's length from its header, so a long reference costs no decode to reject."""
    try:
        with wave.open(str(path)) as handle:
            framerate = handle.getframerate()
            return handle.getnframes() / framerate if framerate else 0.0
    except (wave.Error, OSError, EOFError):
        return 0.0


def _accepts_reference(path: Path) -> bool:
    """Whether the packaged model spec takes a reference clip, which is the cloning path."""
    entries = _safe_spec(path).get("options", {}).get("request", []) if path.is_file() else []
    return any(entry.get("name") == "reference_text" for entry in entries)


def _packaged_spec(path: Path) -> dict[str, Any]:
    """The AudioCpp model spec embedded in an installed GGUF."""
    return json.loads(read_metadata(path).get("audiocpp.model_spec.json", "{}"))


def _request_option_names(model: str) -> frozenset[str]:
    """The request options the installed model declares. Empty when its spec names none."""
    try:
        path = model_cfg.path(model)
    except KeyError:
        return frozenset()
    if not path.is_file():
        return frozenset()
    entries = _packaged_spec(path).get("options", {}).get("request", [])
    return frozenset(entry["name"] for entry in entries if "name" in entry)


def accepted_request_options(model: str) -> frozenset[str]:
    """Declared options plus the spellings audio.cpp accepts for them. Empty when the spec names none."""
    declared = _request_option_names(model)
    return declared | {alias for alias, canonical in REQUEST_OPTION_ALIASES.items() if canonical in declared}


def _builtin_voices(path: Path) -> list[dict[str, object]]:
    """Voice presets declared by the GGUF: the UI list, else a voice_id request enum."""
    spec = _packaged_spec(path)
    voices = spec.get("ui", {}).get("_builtin_voices", [])
    if not voices:
        voices = next(
            (
                entry.get("values", [])
                for entry in spec.get("options", {}).get("request", [])
                if entry.get("name") == "voice_id"
            ),
            [],
        )
    return [{"id": voice, "available": True} for voice in voices]


def voice_data(
    model: str,
    spec: dict[str, Any] | None,
    voices: list[dict[str, object]] | None = None,
    *,
    models_provider: Callable[[], list[dict[str, object]]] | None = None,
) -> dict[str, object]:
    """the light Ming checkpoint takes a preset speaker or a cloned reference, so both lists apply.

    and the page marks which names are references
    rather than packaged speakers.
    """
    catalog = configured_models() if models_provider is None else models_provider()
    clone = next((row["clone"] for row in catalog if row["id"] == model), False)
    references: list[dict[str, object]] | None = voices
    if clone and references is None:
        references = configured_voices()
    if spec and _declares_voice_presets(spec):
        path = Path(spec["path"])
        presets = _builtin_voices(path) if path.is_file() else []
        if clone:
            reference_rows = references or []
            return {
                "voice_mode": "both",
                "voices": presets + reference_rows,
                "clone_voices": [voice["id"] for voice in reference_rows],
                "default_voice": _model_default_voice(model, spec),
            }
        return {"voice_mode": "builtin", "voices": presets, "default_voice": _model_default_voice(model, spec)}
    if clone:
        return {
            "voice_mode": "clone",
            "voices": references or [],
            "default_voice": speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value,
        }
    return {"voice_mode": "none", "voices": [], "default_voice": ""}


def _safe_spec(path: Path) -> dict[str, Any]:
    """The packaged spec, or empty when the file is absent or not a readable GGUF."""
    try:
        return _packaged_spec(path)
    except (OSError, ValueError):
        return {}


def _voice_option(path: Path) -> dict[str, Any]:
    """The packaged voice_id option, empty when the model takes no preset voice."""
    entries = _safe_spec(path).get("options", {}).get("request", [])
    return next((entry for entry in entries if entry.get("name") == "voice_id"), {})


def _declares_voice_presets(spec: dict[str, Any]) -> bool:
    """Whether the model speaks its own named voices. A clone-only checkpoint declares none here."""
    return spec.get("family") in speech_cfg.TTS_FAMILY_DEFAULT_VOICE


def _model_default_voice(model: str, spec: dict[str, Any] | None) -> str:
    """The voice this model speaks when a request names none: its family pick, else its packaged default."""
    if not spec:
        return ""
    family = spec.get("family")
    if family in speech_cfg.TTS_FAMILY_DEFAULT_VOICE:
        return speech_cfg.TTS_FAMILY_DEFAULT_VOICE[family]
    path = Path(spec["path"])
    if not path.is_file():
        return ""
    option = _voice_option(path)
    return str(option.get("default") or next(iter(option.get("values") or []), ""))


def supports_clone(model: str, *, models: list[dict[str, object]] | None = None) -> bool:
    available = configured_models() if models is None else models
    return any(row["id"] == model and row["clone"] for row in available)


class ComparisonCatalog(TypedDict):
    """What the comparison page loads: selectable voices, clone models and built reference clips."""

    voices: list[dict[str, object]]
    models: list[dict[str, object]]
    variants: list[str]


def _voice_variants(voice: dict[str, object]) -> list[str]:
    value = voice.get("variants")
    return [str(item) for item in value] if isinstance(value, list) else []


def comparison_catalog(
    *,
    config_path: Path | None = None,
    accepts_reference: Callable[[Path], bool] | None = None,
    clone_voices: CloneVoices | None = None,
    scan: VoiceScan | None = None,
) -> ComparisonCatalog:
    """Voices, clone models and the built reference variants a comparison can choose between."""
    voices = configured_voices(clone_voices=clone_voices, scan=scan)
    variants = sorted({variant for voice in voices if voice["available"] for variant in _voice_variants(voice)})
    return {
        "voices": voices,
        "models": configured_models(config_path=config_path, accepts_reference=accepts_reference),
        "variants": variants,
    }


def validate_comparison(
    payload: Payload,
    *,
    models: list[dict[str, object]] | None = None,
    clone_voices: tuple[str, ...] | None = None,
    resolve_reference: Callable[..., tuple[str, str] | None] | None = None,
) -> None:
    available = configured_models() if models is None else models
    if not any(model["id"] == payload.get("model") and model["installed"] and model["clone"] for model in available):
        raise ComparisonSelectionError(
            "Comparison requires an installed, configured clone-capable model; no fallback was used"
        )
    voice = str(payload.get("voice", ""))
    voices = speech_cfg.AUDIOCPP_PROXY_CLONE_VOICES if clone_voices is None else clone_voices
    reference = resolve_voice_ref if resolve_reference is None else resolve_reference
    if voice not in voices or reference(voice) is None:
        raise ComparisonSelectionError(f"Comparison voice {voice!r} has no usable reference; no fallback was used")
