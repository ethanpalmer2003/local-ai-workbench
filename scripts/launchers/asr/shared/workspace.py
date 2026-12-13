"""Shared speech-workspace sessions. Backend adapters supply the chat starter."""

import json
import threading

from scripts.config import project_config as project_cfg
from scripts.launchers import launcher_config as cfg
from scripts.launchers.asr import server
from scripts.launchers.asr.shared import practice_models
from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime
from scripts.launchers.asr.shared.practice_selection import Selection
from scripts.launchers.runtime.execution_context import execution_context


def run_session_dispatch(
    args, controls, start_chat, start_image=None, image_mode="on-demand", start_comfyui=None, server_ready=None
) -> bool:
    """Build the runtime and handler for in-process dispatch, then wait until stopped or restarted."""
    runtime = PracticeRuntime(
        controls, start_chat, execution_context(), args.no_tts, start_image, image_mode, start_comfyui
    )
    stop = threading.Event()
    handler, sessions = server.make_handler(
        controls.engine, runtime.chat_url(), runtime.speech_url(), controls, runtime
    )
    try:
        runtime.persist()
        if server_ready is not None:
            server_ready(handler, server.DispatchServer(stop))
        stop.wait()
    finally:
        sessions.close()
        runtime.close()
    return bool(handler.restart_requested)


def _saved_engine(requested: str) -> tuple[cfg.AsrStartupEngine, str | None]:
    """The saved transcription engine when the enum still carries it, else the default with a correction note."""
    try:
        return cfg.AsrStartupEngine(requested), None
    except ValueError:
        engine = cfg.ASR_SERVICE.engine
        note = f"Saved asr selection '{requested}' is no longer a transcription engine. Using default '{engine.value}'."
        return engine, note


def saved_controls(requested: str | None = None) -> Selection:
    """The persisted selection refreshed against current engines. Shared by the module entry and workbench host."""
    state = project_cfg.component("asr/shared").state_dir / "practice_models.json"
    saved = json.loads(state.read_text(encoding="utf-8")) if state.is_file() else {}
    engine, engine_error = _saved_engine(requested or saved.get("asr", cfg.ASR_SERVICE.engine.value))
    controls = Selection(engine, saved.get("tts"), saved.get("llm"))
    if engine_error:
        controls.error = f"{controls.error}; {engine_error}" if controls.error else engine_error
    practice_models.active_tts_id = controls.tts
    return controls
