"""Shared speech-workspace sessions. Backend adapters supply the chat starter."""

import json

from scripts.config import project_config as project_cfg
from scripts.launchers import launcher_config as cfg
from scripts.launchers.asr.shared import practice_models
from scripts.launchers.asr.shared.practice_selection import Selection


def _saved_engine(requested: str) -> tuple[cfg.AsrStartupEngine, str | None]:
    """The saved transcription engine when the enum still carries it, else the default with a correction note."""
    try:
        return cfg.AsrStartupEngine(requested), None
    except ValueError:
        engine = cfg.LANGUAGE_PRACTICE.asr_engine or cfg.AsrStartupEngine.COHERE
        note = f"Saved asr selection '{requested}' is no longer a transcription engine. Using default '{engine.value}'."
        return engine, note


def saved_controls(requested: str | None = None) -> Selection:
    """The persisted selection refreshed against current engines. Shared by the module entry and workbench host.

    Nothing saved means the LANGUAGE_PRACTICE defaults: Selection resolves them itself.
    """
    state = project_cfg.component("asr/shared").state_dir / "practice_models.json"
    saved = json.loads(state.read_text(encoding="utf-8")) if state.is_file() else {}
    saved_engine = requested or saved.get("asr")
    engine, engine_error = _saved_engine(saved_engine) if saved_engine else (None, None)
    controls = Selection(engine, saved.get("tts"), saved.get("llm"))
    if engine_error:
        controls.error = f"{controls.error}; {engine_error}" if controls.error else engine_error
    practice_models.active_tts_id = controls.tts
    return controls
