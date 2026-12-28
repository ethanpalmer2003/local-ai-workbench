"""Local overlay: every file this repo reads from outside git, reached through this one module."""

import json
import os
from pathlib import Path
from typing import Any, overload

import yaml

from scripts.config import project_config as project_cfg
from scripts.shared.io import atomic

__all__ = [
    "chat_cards",
    "default_speaker",
    "default_voice",
    "model_overlay_path",
    "private_audit_script",
    "set_ui_setting",
    "setting",
    "speakers",
    "ui_setting",
    "voice_dir",
    "voice_ids",
    "voice_sources_path",
    "voices_dir",
]


def _overlay_dir(root: Path | None = None) -> Path:
    """Root of the local overlay. AI_LOCAL_OVERLAY_DIR lets another checkout supply the same tree."""
    if root is not None:
        return root
    return Path(os.environ.get("AI_LOCAL_OVERLAY_DIR") or project_cfg.LOCAL_OVERLAY_DIR)


def voices_dir() -> Path:
    """Downloaded clip libraries. Assets like model weights, not authored overlay config."""
    return Path(os.environ.get("AI_VOICES_DIR") or project_cfg.VOICES_DIR)


def _kobold_dir() -> Path:
    return _overlay_dir() / "kobold"


def _prompts_dir() -> Path:
    return _overlay_dir() / "prompts"


def voice_sources_path(root: Path | None = None) -> Path:
    """Manifest of downloadable voice sources. Absent means no voice pipeline entries."""
    return _overlay_dir(root) / "voice_sources.yaml"


def _speakers_path(root: Path | None = None) -> Path:
    """Private speaker profiles linking clone voices, visual descriptions and image LoRAs."""
    return _overlay_dir(root) / "speakers.yaml"


def speakers(root: Path | None = None) -> dict[str, object]:
    """Speaker entries from the overlay manifest. Malformed or absent entries are empty."""
    path = _speakers_path(root)
    if not path.is_file():
        return {}
    payload = _manifest(path)
    entries = payload.get("speakers")
    return entries if isinstance(entries, dict) else {}


def model_overlay_path() -> Path:
    """Extra model catalog entries: chat LoRAs and other personal weights."""
    return _overlay_dir() / "models.overlay.yaml"


def private_audit_script() -> Path:
    """The overlay's own scan of the public tree. Absent means no private audit on this machine."""
    return _overlay_dir() / "tools" / "private_audit.py"


def _yaml_mapping(path: Path) -> dict[str, Any]:
    """Read one YAML mapping, or an empty mapping when the file cannot be read or parsed."""
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _manifest(path: Path) -> dict[str, Any]:
    """One hand-authored overlay manifest. YAML so the file can carry comments.

    A malformed or unreadable overlay reads as empty, the same rule `overrides` keeps: the overlay may
    change what a launcher does, never whether it starts.
    """
    return _yaml_mapping(path)


def voice_ids(root: Path | None = None) -> tuple[str, ...]:
    """Ids from the manifest, else the folders already present under the input tree.

    A superseded id sorts last, so the first voice a picker offers is a current one.
    """
    manifest = voice_sources_path(root)
    if manifest.is_file():
        payload = _manifest(manifest)
        voices = payload.get("voices") or {}
        if voices:
            superseded = _superseded_voices(root)
            return tuple(sorted(voices, key=lambda name: (name in superseded, name)))
    folder = voices_dir()
    if folder.is_dir():
        return tuple(sorted(path.name for path in folder.iterdir() if path.is_dir()))
    return ()


def _superseded_voices(root: Path | None = None) -> dict[str, str]:
    """Voice ids replaced by another id: `superseded_by` keeps the old clips usable but secondary."""
    manifest = voice_sources_path(root)
    if not manifest.is_file():
        return {}
    payload = _manifest(manifest)
    pairs: dict[str, str] = {}
    for name, entry in (payload.get("voices") or {}).items():
        replacement = entry.get("superseded_by") if isinstance(entry, dict) else None
        if isinstance(replacement, str) and replacement and replacement != name:
            pairs[name] = replacement
    return pairs


def default_speaker(root: Path | None = None) -> str:
    """The speaker entry named by `default` in speakers.yaml, else the first entry, else empty."""
    entries = speakers(root)
    if not entries:
        return ""
    chosen = _manifest(_speakers_path(root)).get("default")
    if isinstance(chosen, str) and chosen in entries:
        return chosen
    return next(iter(entries))


def default_voice(root: Path | None = None) -> str:
    """The default speaker's voice, else the first discovered voice id, else empty."""
    ids = voice_ids(root)
    fallback = ids[0] if ids else ""
    speaker = default_speaker(root)
    if speaker:
        raw = speakers(root).get(speaker)
        voice = raw.get("voice") if isinstance(raw, dict) else None
        chosen = voice if isinstance(voice, str) and voice else speaker
        if chosen and (not ids or chosen in ids):
            return chosen
    return fallback


def voice_dir(voice_id: str) -> Path:
    return voices_dir() / voice_id


def chat_cards() -> dict[str, Path]:
    """Saved chat/scenario files. The caller decides what to do with them."""
    folder = _kobold_dir()
    if not folder.is_dir():
        return {}
    return {path.stem: path for path in sorted(folder.glob("*")) if path.suffix in (".txt", ".json")}


def _tone_prompt() -> str | None:
    """Voice/tone instruction text used by the TTS prompt path, when one is supplied."""
    for name in ("tone_tags.txt", "tone_instructions.txt"):
        path = _prompts_dir() / name
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return None


def _overrides_path() -> Path:
    """Optional overlay file that replaces code-owned defaults with personal ones."""
    return _overlay_dir() / "defaults.yaml"


def _overrides() -> dict[str, object]:
    path = _overrides_path()
    if not path.is_file():
        return {}
    return _yaml_mapping(path)


@overload
def setting(key: str, fallback: str) -> str: ...


@overload
def setting(key: str, fallback: bool) -> bool: ...


@overload
def setting(key: str, fallback: int) -> int: ...


@overload
def setting(key: str, fallback: float) -> float: ...


@overload
def setting(key: str, fallback: dict[str, object]) -> dict[str, object]: ...


def setting(key: str, fallback: object) -> object:
    """Dotted lookup in the overlay's defaults.yaml, e.g. setting("chat.tts.model", "").

    A missing key, a wrong container type or a value of the wrong type keeps the
    repository default, so the overlay can never break a launcher.
    """
    node: object = _overrides()
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return fallback
        node = node[part]
    if isinstance(fallback, bool):
        return node if isinstance(node, bool) else fallback
    if isinstance(fallback, str):
        return node if isinstance(node, str) else fallback
    if isinstance(fallback, int):
        return node if isinstance(node, int) and not isinstance(node, bool) else fallback
    if isinstance(fallback, float):
        return node if isinstance(node, (int, float)) and not isinstance(node, bool) else fallback
    return node if isinstance(node, dict) else fallback


def _ui_settings_path() -> Path:
    """Small UI/workflow choices kept apart from hand-authored defaults.yaml comments."""
    return _overlay_dir() / "ui.json"


def ui_setting(key: str, fallback: str = "") -> str:
    """One string from the overlay's ui.json, else the fallback."""
    path = _ui_settings_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback
    value = payload.get(key) if isinstance(payload, dict) else None
    return value if isinstance(value, str) else fallback


def set_ui_setting(key: str, value: str) -> None:
    """Persist one string in the overlay's ui.json without touching defaults.yaml."""
    path = _ui_settings_path()
    payload = atomic.read_json_object(path)
    payload[key] = value
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    atomic.write_text(path, text)
