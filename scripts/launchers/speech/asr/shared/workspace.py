"""Shared speech-workspace sessions. Backend adapters supply the chat starter."""

import json

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.speech.asr.shared import practice_models
from scripts.launchers.speech.asr.shared.practice_selection import Selection


def _saved_engine(requested: str) -> tuple[profile_cfg.AsrStartupEngine, str | None]:
    """The saved transcription engine when the enum still carries it, else the default with a correction note."""
    try:
        return profile_cfg.AsrStartupEngine(requested), None
    except ValueError:
        engine = profile_cfg.LANGUAGE_PRACTICE.asr_engine or profile_cfg.AsrStartupEngine.COHERE
        note = f"Saved asr selection '{requested}' is no longer a transcription engine. Using default '{engine.value}'."
        return engine, note


def saved_controls(requested: str | None = None) -> Selection:
    """The persisted selection refreshed against current engines. Shared by the module entry and workbench host.

    Nothing saved means the plain workbench defaults: Selection resolves them itself.
    """
    state = project_cfg.component("speech/asr/shared").state_dir / "practice_models.json"
    saved = json.loads(state.read_text(encoding="utf-8")) if state.is_file() else {}
    if not isinstance(saved, dict):
        raise ValueError("Expected a JSON object")
    saved_engine = requested or saved.get("asr")
    engine, engine_error = _saved_engine(saved_engine) if saved_engine else (None, None)
    controls = Selection(
        engine, saved.get("tts"), saved.get("llm"), image=saved.get("image"), videogen=saved.get("videogen")
    )
    if engine_error:
        controls.error = f"{controls.error}; {engine_error}" if controls.error else engine_error
    practice_models.active_tts_id = controls.tts
    practice_models.active_llm_id = controls.llm
    return controls
