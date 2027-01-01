"""Canonical model catalog: data file, loader, and generated Python IDs.

The declared values a catalog entry may carry. The profile check compares against the same enum.
"""

import json
import re
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

import yaml

from src.config import local_overlay
from src.config import project_config as project_cfg
from src.config.shared.adoption import COOLDOWN_DAYS
from src.config.shared.framework_taxonomy import PURPOSE_TITLES, stage_for_category
from src.config.shared.framework_taxonomy import PURPOSES as CATEGORIES
from src.shared.io import atomic

from .types import ModelDownload

CHAT_CATEGORIES = ("llm-chat", "llm-multilingual")
CATEGORY_LABELS: dict[str, str] = {
    **PURPOSE_TITLES,
    "asr-multilingual": "Multilingual ASR",
    "llm-coding-dense": "Dense coding LLM",
    "llm-coding-moe": "MoE coding LLM",
}


def category_label(category: str) -> str:
    """The frontend label for a backend model category."""
    return CATEGORY_LABELS.get(category, category.replace("-", " ").title())


class SpeechClass(str, Enum):
    """What a TTS model can serve: no special speech need, fast multilingual speech, or voice design."""

    NONE = "none"
    FAST_MULTILINGUAL = "fast-multilingual"
    VOICE_DESIGN = "voice-design"


SPEECH_CLASSES = tuple(item.value for item in SpeechClass)
CATALOG_PATH = project_cfg.MODELS_CONFIG_DIR / "catalog.json"
IDS_PATH = project_cfg.MODELS_CONFIG_DIR / "ids.py"
CATALOG_VERSION = 1
SHA256 = re.compile(r"^[a-f0-9]{64}$")


def filename_from_destination(group: str, destination: str) -> str:
    base = project_cfg.component(group).models_dir.relative_to(project_cfg.DATA_DIR)
    return Path(destination).relative_to(base).as_posix()


def _destination(group: str, label: str, raw: dict[str, Any], destinations: set[str]) -> tuple[str, str]:
    """Resolve the filename/destination pair and prove it stays inside the owner."""
    filename = raw.get("filename")
    destination = raw.get("destination")
    if destination is None:
        if not filename:
            raise ValueError(f"Model {label} needs filename or destination")
        destination = project_cfg.model_destination(group, str(filename))
    if filename is None:
        filename = filename_from_destination(group, str(destination))
    destination = str(destination)
    if Path(destination).is_absolute() or ".." in Path(destination).parts:
        raise ValueError(f"Model destination must be relative: {label}")
    if destination in destinations:
        raise ValueError(f"Duplicate model destination: {destination}")
    target = (project_cfg.DATA_DIR / destination).resolve()
    if not target.is_relative_to(project_cfg.component(group).models_dir.resolve()):
        raise ValueError(f"Model destination is outside its owner: {label}")
    if filename is not None:
        expected = filename_from_destination(group, destination)
        if str(filename) != expected:
            raise ValueError(f"Model filename does not match its destination: {label}")
    return str(filename), destination


class DownloadFields(NamedTuple):
    """The source fields one catalog entry declares: url and hash."""

    url: str | None
    sha256: str | None


def _download_fields(raw: dict[str, Any], label: str) -> DownloadFields:
    """A pinned sha256 stands in for a URL: manual downloads (unrecorded source) verify by hash."""
    url = raw.get("url")
    sha256 = raw.get("sha256")
    if sha256 is not None and not SHA256.match(str(sha256)):
        raise ValueError(f"Invalid SHA256 for {label}")
    return DownloadFields((str(url) if url else None), (str(sha256) if sha256 else None))


def _entry(raw: dict[str, Any], labels: set[str], destinations: set[str]) -> ModelDownload:
    """Validate one catalog entry and register its uniqueness keys."""
    category = str(raw.get("category", ""))
    label = str(raw.get("label", ""))
    if category not in CATEGORIES:
        raise ValueError(f"Unknown model category for {label}: {category}")
    group = project_cfg.model_group(label)
    if label in labels:
        raise ValueError(f"Duplicate model label: {label}")
    filename, destination = _destination(group, label, raw, destinations)
    if label != destination:
        raise ValueError(f"Model label must equal its data-relative destination: {label} != {destination}")
    stage = stage_for_category(category)
    if stage is None or Path(destination).parts[0] != stage:
        raise ValueError(f"Model destination must use its stage family folder {stage}: {destination}")
    url, sha256 = _download_fields(raw, label)
    speech_class = raw.get("speech_class")
    if speech_class is not None and (speech_class not in SPEECH_CLASSES or not category.startswith("tts")):
        raise ValueError(f"Invalid speech class for {label}: {speech_class}")
    labels.add(label)
    destinations.add(destination)
    return ModelDownload(
        group,
        label,
        url,
        destination,
        str(raw.get("notes") or ""),
        sha256,
        str(raw["source_page"]) if raw.get("source_page") else None,
        filename,
        category,
        str(speech_class) if speech_class else None,
        int(raw.get("cooldown_days") or COOLDOWN_DAYS),
    )


def _build(payload: dict[str, Any]) -> tuple[ModelDownload, ...]:
    if payload.get("version") != CATALOG_VERSION:
        raise ValueError(f"Unsupported model catalog version: {payload.get('version')}")
    raw_models = payload.get("models")
    if not isinstance(raw_models, list):
        raise ValueError("Model catalog 'models' must be a list")
    models: list[ModelDownload] = []
    labels: set[str] = set()
    destinations: set[str] = set()
    for raw in raw_models:
        if not isinstance(raw, dict):
            raise ValueError("Model catalog entries must be objects")
        models.append(_entry(raw, labels, destinations))
    return tuple(models)


@lru_cache(maxsize=8)
def _load(path: str, overlay: bool, overlay_path: str = "") -> tuple[ModelDownload, ...]:
    """personal entries stay in the local overlay, never in the tracked catalog."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object")
    overlay_file = Path(overlay_path) if overlay_path else local_overlay.model_overlay_path()
    if overlay and Path(path) == CATALOG_PATH.resolve() and overlay_file.is_file():
        payload_overlay = yaml.safe_load(overlay_file.read_text(encoding="utf-8"))
        extra = (payload_overlay or {}).get("models") or []
        payload["models"] = [*payload.get("models", []), *extra]
    return _build(payload)


def load_catalog(
    path: Path | None = None, overlay: bool = True, *, overlay_path: Path | None = None
) -> tuple[ModelDownload, ...]:
    """MODELS includes the local overlay. The tracked ids.py is generated with overlay=False."""
    return _load(str((path or CATALOG_PATH).resolve()), overlay, "" if overlay_path is None else str(overlay_path))


def clear_cache() -> None:
    _load.cache_clear()


MODELS = load_catalog()


def models_for(category: str) -> tuple[ModelDownload, ...]:
    """Exact category or its family prefix: llm returns coding, chat, multilingual and projector rows."""
    return tuple(
        model for model in load_catalog() if model.category == category or model.category.startswith(category + "-")
    )


def first_by_filename_prefix(category: str, prefix: str) -> ModelDownload | None:
    """First entry in a category whose recorded filename starts with prefix, e.g. a package's unet/ diffusion model."""
    return next((model for model in models_for(category) if (model.filename or "").startswith(prefix)), None)


def get(label: str) -> ModelDownload:
    key = str(label)
    for model in load_catalog():
        if model.label == key:
            return model
    raise KeyError(f"Unknown model catalog ID: {key}")


def path(label: str) -> Path:
    return get(label).path


def filename(label: str) -> str:
    model = get(label)
    if model.filename is None:
        raise KeyError(f"No filename recorded for model: {label}")
    return model.filename


def destination(label: str) -> str:
    return get(label).destination


def label_for_path(value: Path) -> str | None:
    candidate = value.resolve()
    for model in load_catalog():
        target = model.path.resolve()
        if candidate == target:
            return model.label
        marker = "-00001-of-"
        if marker in target.name:
            prefix = target.name.split(marker, 1)[0]
            if candidate.parent == target.parent and candidate.name.startswith(prefix + "-"):
                return model.label
    return None


def entry_dict(model: ModelDownload) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "category": model.category,
        "label": model.label,
        "filename": model.filename,
        "url": model.url,
        "notes": model.notes,
        "sha256": model.sha256,
        "source_page": model.source_page,
        "speech_class": model.speech_class,
    }
    return entry


def _read(path: Path) -> dict[str, Any]:
    """The tracked catalog is JSON. A hand-authored overlay file is YAML."""
    text = path.read_text(encoding="utf-8")
    payload = yaml.safe_load(text) if path.suffix in (".yaml", ".yml") else json.loads(text)
    return payload if isinstance(payload, dict) else {}


def load_entries(path: Path | None = None) -> list[dict[str, Any]]:
    payload = _read(path or CATALOG_PATH)
    return list(payload.get("models") or [])


def overlay_path() -> Path:
    """The local overlay that carries local entries. Absent when no overlay checkout exists."""
    return local_overlay.model_overlay_path()


def entry_home(label: str, *, catalog_path: Path | None = None, overlay: Path | None = None) -> Path:
    """The file that lists this label: the tracked catalog first, otherwise the local overlay."""
    public = CATALOG_PATH if catalog_path is None else catalog_path
    if any(str(entry.get("label")) == label for entry in load_entries(public)):
        return public
    return overlay_path() if overlay is None else overlay


def _save_entries(entries: list[dict[str, Any]], target: Path) -> None:
    if target == CATALOG_PATH:
        save_catalog(entries)
    else:
        save_catalog(entries, target)


def upsert_entry(
    entry: dict[str, Any], path: Path | None = None, *, catalog_path: Path | None = None, overlay: Path | None = None
) -> Path:
    """Add or replace one entry in an explicit file, or in the file that already covers it."""
    target = path or entry_home(str(entry.get("label")), catalog_path=catalog_path, overlay=overlay)
    entries = [item for item in load_entries(target) if str(item.get("label")) != str(entry.get("label"))]
    _save_entries([*entries, entry], target)
    return target


def remove_entry(label: str, *, catalog_path: Path | None = None, overlay: Path | None = None) -> Path | None:
    """Drop one entry from its owning file. None when no file lists it."""
    home = entry_home(label, catalog_path=catalog_path, overlay=overlay)
    if not home.is_file():
        return None
    entries = load_entries(home)
    kept = [entry for entry in entries if str(entry.get("label")) != label]
    if len(kept) == len(entries):
        return None
    _save_entries(kept, home)
    return home


def _update_entry(
    label: str, changes: dict[str, Any], *, catalog_path: Path | None = None, overlay: Path | None = None
) -> Path | None:
    """Apply field changes to one entry in its owning file. Everything else about the entry stays put."""
    home = entry_home(label, catalog_path=catalog_path, overlay=overlay)
    if not home.is_file():
        return None
    entries = load_entries(home)
    updated = [{**entry, **changes} if str(entry.get("label")) == label else entry for entry in entries]
    if updated == entries:
        return None
    _save_entries(updated, home)
    return home


def rename_entry(
    old_label: str, new_label: str, *, catalog_path: Path | None = None, overlay: Path | None = None
) -> Path | None:
    """Rename one entry's label in its owning file. Destination and weights stay put."""
    return _update_entry(old_label, {"label": new_label}, catalog_path=catalog_path, overlay=overlay)


def set_entry_category(
    label: str, category: str, *, catalog_path: Path | None = None, overlay: Path | None = None
) -> Path | None:
    """Set one entry's category in its owning file. The label and destination stay put."""
    return _update_entry(label, {"category": category}, catalog_path=catalog_path, overlay=overlay)


def set_entry_filename(
    label: str, filename: str, *, catalog_path: Path | None = None, overlay: Path | None = None
) -> Path | None:
    """Set one entry's filename in its owning file. The label stays put."""
    return _update_entry(label, {"filename": filename}, catalog_path=catalog_path, overlay=overlay)


def set_entry_path(
    old_label: str, new_label: str, filename: str, *, catalog_path: Path | None = None, overlay: Path | None = None
) -> Path | None:
    """Move one entry to its new data-relative label and filename together."""
    return _update_entry(
        old_label, {"label": new_label, "filename": filename}, catalog_path=catalog_path, overlay=overlay
    )


def validate_entries(entries: list[dict[str, Any]]) -> None:
    _build({"version": CATALOG_VERSION, "models": entries})


def save_catalog(entries: list[dict[str, Any]], path: Path | None = None) -> None:
    """validate before writing. Group is derived from the label and never stored."""
    target = path or CATALOG_PATH
    cleaned = [{key: value for key, value in entry.items() if key != "group"} for entry in entries]
    payload = {"version": CATALOG_VERSION, "models": cleaned}
    _build(payload)
    if target.suffix in (".yaml", ".yml"):
        text = yaml.safe_dump(payload, sort_keys=False, default_flow_style=False, width=120, allow_unicode=True)
    else:
        text = json.dumps(payload, indent=2) + "\n"
    atomic.write_text(target, text)
    clear_cache()


def constant_name(label: str) -> str:
    name = re.sub(r"[^0-9A-Za-z]+", "_", label).strip("_").upper()
    if not name or not name[0].isalpha():
        name = "MODEL_" + name
    return name


def assert_tracked_only(models: tuple[ModelDownload, ...]) -> None:
    """Refuse a model set that carries a label only the local overlay lists.

    The tracked catalog is public, so an overlay label reaching it is a personal entry in a shared tree.
    Called by the writer rather than left to each caller's care.
    """
    tracked = {model.label for model in load_catalog(overlay=False)}
    overlay = {model.label for model in models} - tracked
    if overlay:
        raise ValueError(f"refusing to write overlay entries into a tracked file: {', '.join(sorted(overlay)[:3])}")


def render_ids(models: tuple[ModelDownload, ...] | None = None) -> str:
    """ids.py is tracked, so it is rendered from the tracked catalog. The local overlay never reaches it."""
    models = load_catalog(overlay=False) if models is None else models
    used: set[str] = set()
    lines = []
    for model in sorted(models, key=lambda item: item.label):
        base = constant_name(model.label)
        name = base
        suffix = 2
        while name in used:
            name = f"{base}_{suffix}"
            suffix += 1
        used.add(name)
        line = f"    {name} = {json.dumps(model.label)}"
        if len(line) > 120:
            line = f"    {name} = (\n        {json.dumps(model.label)}\n    )"
        lines.append(line)
    body = "\n".join(lines) if lines else "    pass"
    return (
        '"""Generated by src.config.models.catalog; do not edit by hand."""\n\n'
        "from enum import StrEnum\n\n\n"
        "class ModelId(StrEnum):\n"
        f"{body}\n"
    )


def write_ids(models: tuple[ModelDownload, ...] | None = None, path: Path | None = None) -> None:
    """Render the tracked `ids.py`, which never carries an overlay entry.

    A caller that passes `models` is checked, not trusted: a tuple loaded with the overlay would copy
    personal labels into the tracked file, and the write itself would still succeed. `models` exists so
    `model_admin` can render from a catalog it just edited, not to choose which catalog.
    """
    models = models if models is not None else load_catalog(overlay=False)
    assert_tracked_only(models)

    target = path or IDS_PATH
    atomic.write_text(target, render_ids(models))


def ids_match(models: tuple[ModelDownload, ...] | None = None, path: Path | None = None) -> bool:
    """ids.py reflects the tracked catalog. Overlay entries are deliberately absent."""
    target = path or IDS_PATH
    models = models if models is not None else load_catalog(overlay=False)
    return target.is_file() and target.read_text(encoding="utf-8") == render_ids(models)
