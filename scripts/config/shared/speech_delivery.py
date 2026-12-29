"""One delivery preference order and persisted model-specific overrides for speech clients.

Default delivery for every speech surface: prefer true streaming, then sentence-level chunks, then one
whole response. Each surface passes only the modes its framework supports, so the unsupported ones fall
through, and a saved per-model override under the shared state directory replaces the default.

True incremental streaming backends. ASR_CHUNKED adds VAD/segment backends that must never be called streaming.
"""

import json
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.io import atomic

MODES = ("streaming", "chunked", "whole")
ASR_STREAMING = ("audiocpp-nemotron", "audiocpp-qwen3", "nemo-speechcpp", "parakeetcpp-nemotron-streaming")
ASR_CHUNKED = (
    *ASR_STREAMING,
    "speechcpp",
    "whispercpp-vulkan-fa",
    "parakeetcpp-v3",
    "parakeetcpp-fluid",
    "audiocpp-cohere2",
)
_LOCK = threading.RLock()


def tts_supported(streaming: bool) -> list[str]:
    """Ordered TTS modes: true streaming when available, then sentence chunks, then whole responses."""
    return ["streaming", "chunked", "whole"] if streaming else ["chunked", "whole"]


def _state_path() -> Path:
    return project_cfg.component("shared").state_dir / "speech_delivery.json"


def overrides(path: Path | None = None) -> dict[str, str]:
    with _LOCK:
        source = _state_path() if path is None else path
        if not source.is_file():
            return {}
        payload = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return {}
        return payload.get("overrides", {})


def save(stage: str, model: str, mode: str, *, path: Path | None = None) -> None:
    if stage not in ("asr", "llm", "tts") or mode not in ("auto", *MODES):
        raise ValueError("Invalid delivery stage or mode")
    with _LOCK:
        values = overrides(path)
        key = f"{stage}:{model}"
        if mode == "auto":
            values.pop(key, None)
        else:
            values[key] = mode
        target = _state_path() if path is None else path
        atomic.write_text(target, json.dumps({"version": 1, "overrides": values}, indent=2))


def resolve(
    stage: str, model: str, supported: Sequence[str], values: dict[str, str] | None = None, *, path: Path | None = None
) -> dict[str, Any]:
    requested = (overrides(path) if values is None else values).get(f"{stage}:{model}", "auto")
    order = MODES[MODES.index(requested) :] if requested in MODES else MODES
    chain = [mode for mode in order if mode in supported]
    return {
        "model": model,
        "requested": requested,
        "supported": list(supported),
        "mode": chain[0] if chain else "whole",
        "fallbacks": chain[1:],
    }


def asr_plan(engine: str, values: dict[str, str] | None = None) -> dict[str, Any]:
    supported = [
        mode
        for mode, available in (
            ("streaming", engine in ASR_STREAMING),
            ("chunked", engine in ASR_CHUNKED),
            ("whole", True),
        )
        if available
    ]
    return resolve("asr", engine, supported, values)
