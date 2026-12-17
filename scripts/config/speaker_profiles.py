"""Private speaker links between clone voices, visual descriptions and installed image LoRAs."""

import math
from pathlib import Path
from typing import TypedDict

from scripts.config import launcher_base as base_cfg
from scripts.config import local_overlay


class LoraRow(TypedDict):
    file: str
    weight: float


def _installed_loras(folder: Path | None = None) -> list[str]:
    """Image LoRA filenames installed beside the sd.cpp weights."""
    directory = base_cfg.SDCPP_LORA_DIR if folder is None else folder
    if not directory.is_dir():
        return []
    return sorted(path.name for path in directory.iterdir() if path.is_file())


def default_speaker(*, overlay: Path | None = None, loras: Path | None = None) -> str:
    """The default speaker profile id, falling back to the first available profile."""
    rows = profiles(overlay=overlay, loras=loras)
    chosen = local_overlay.default_speaker(overlay)
    if any(row["id"] == chosen for row in rows):
        return chosen
    return str(rows[0]["id"]) if rows else ""


def lora_rows(raw: object, *, folder: Path | None = None) -> list[LoraRow]:
    """Validated installed LoRA rows from a request or overlay value."""
    entries = raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []
    allowed = set(_installed_loras(folder))
    rows: list[LoraRow] = []
    seen: set[str] = set()
    for item in entries:
        if isinstance(item, str):
            file, raw_weight = item, 1.0
        elif isinstance(item, dict):
            file, raw_weight = item.get("file"), item.get("weight", 1.0)
        else:
            continue
        if not isinstance(file, str) or Path(file).name != file or file not in allowed or file in seen:
            continue
        if isinstance(raw_weight, bool) or not isinstance(raw_weight, (int, float)) or not math.isfinite(raw_weight):
            continue
        seen.add(file)
        rows.append({"file": file, "weight": float(raw_weight)})
    return rows


def profiles(*, overlay: Path | None = None, loras: Path | None = None) -> list[dict[str, object]]:
    """Every clone voice once: overlay speaker details first, then voices without an entry."""
    voices = list(local_overlay.voice_ids(overlay))
    known = set(voices)
    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    for key, raw in local_overlay.speakers(overlay).items():
        if not isinstance(key, str) or not key or not isinstance(raw, dict):
            continue
        voice = raw.get("voice") or key
        if not isinstance(voice, str) or voice not in known or voice in seen:
            continue
        label = raw.get("label")
        description = raw.get("description")
        rows.append(
            {
                "id": key,
                "label": label.strip() if isinstance(label, str) and label.strip() else key,
                "voice": voice,
                "description": description.strip() if isinstance(description, str) else "",
                "loras": lora_rows(raw.get("loras"), folder=loras),
            }
        )
        seen.add(voice)
    for voice in voices:
        if voice in seen:
            continue
        rows.append({"id": voice, "label": voice, "voice": voice, "description": "", "loras": []})
        seen.add(voice)
    return rows
