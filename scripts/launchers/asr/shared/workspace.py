"""Shared speech-workspace entry flow. Backend adapters supply the chat starter."""

import argparse
import json
import os
import sys

import requests

from scripts.config import project_config as project_cfg
from scripts.launchers import launch_util
from scripts.launchers import launcher_config as cfg
from scripts.launchers.asr import server
from scripts.launchers.asr.shared import practice_models
from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime
from scripts.launchers.asr.shared.practice_selection import Selection
from scripts.launchers.runtime.browser import open_browser
from scripts.launchers.runtime.execution_context import execution_context


def run_session(
    args,
    controls,
    start_chat,
    start_image=None,
    image_mode="on-demand",
    start_comfyui=None,
    server_ready=None,
    port=None,
) -> bool:

    runtime = PracticeRuntime(
        controls, start_chat, execution_context(), args.no_tts, start_image, image_mode, start_comfyui
    )
    try:

        def on_server(_server):
            runtime.persist()
            if server_ready is not None:
                server_ready(_server)
            if not args.no_browser:
                path = {"llama": "/?ui=llama", "test": "/test/", "workspace": "/practice"}[args.ui]
                if args.ui == "test" and args.test_mode != "all":
                    path += f"?mode={args.test_mode}"
                url = f"http://localhost:{cfg.LLAMACPP_PRACTICE.port}{path}"
                try:
                    open_browser(url)
                except OSError as error:
                    print(f"[FAIL] workspace open failed: {error}", flush=True)

        return bool(
            server.run_proxy(
                controls.engine,
                cfg.LLAMACPP_PRACTICE.host,
                cfg.LLAMACPP_PRACTICE.port if port is None else port,
                runtime.chat_url(),
                runtime.speech_url(),
                on_server,
                controls,
                runtime,
            )
        )
    finally:
        runtime.close()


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


def main(start_chat, start_image=None, start_comfyui=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--transcription-engine",
        choices=[
            item.value
            for item in cfg.AsrStartupEngine
            if item not in (cfg.AsrStartupEngine.EMBEDDED, cfg.AsrStartupEngine.GEMMA_KOBOLD)
        ],
    )
    parser.add_argument("--no-tts", action="store_true")
    parser.add_argument(
        "--image-mode",
        choices=cfg.IMAGE_MODES,
        default=None,
        help="Image residency: on-demand loads per request, with loads at startup, off disables it "
        "(default from the practice profile)",
    )
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--ui", choices=("workspace", "llama", "test"), default="workspace")
    parser.add_argument(
        "--test-mode",
        choices=("all", "asr", "llm", "off"),
        default="all",
        help="Stages enabled on /test/ when --ui test is selected; off starts every toggle off.",
    )
    args = parser.parse_args()
    print(f"[INFO] Starting speech workspace on port {cfg.LLAMACPP_PRACTICE.port}", flush=True)
    reuse = cfg.LAUNCH.existing_service_policy == cfg.ExistingServicePolicy.REUSE
    if reuse and launch_util.port_listening(cfg.LLAMACPP_PRACTICE.port):
        url = f"http://127.0.0.1:{cfg.LLAMACPP_PRACTICE.port}/proxy/config"
        try:
            is_practice_gateway = requests.get(url, timeout=2).json().get("practice_gateway") is True
        except (requests.RequestException, json.JSONDecodeError):
            is_practice_gateway = False
        if not is_practice_gateway:
            raise RuntimeError("Practice port is occupied by an unhealthy or unrelated service")
        print(f"[INFO] Reusing practice service on port {cfg.LLAMACPP_PRACTICE.port}")
        if not args.no_browser:
            path = {"llama": "/?ui=llama", "test": "/test/", "workspace": "/practice"}[args.ui]
            if args.ui == "test" and args.test_mode != "all":
                path += f"?mode={args.test_mode}"
            open_browser(f"http://localhost:{cfg.LLAMACPP_PRACTICE.port}{path}")
        return
    launch_util.prepare_service_port(cfg.LLAMACPP_PRACTICE.port, "speech workspace")
    controls = saved_controls(args.transcription_engine)
    try:
        restart = run_session(
            args, controls, start_chat, start_image, args.image_mode or cfg.LANGUAGE_PRACTICE.image, start_comfyui
        )
    except KeyboardInterrupt:
        return
    if restart:
        original = getattr(sys, "orig_argv", [sys.executable, sys.argv[0], *sys.argv[1:]])
        command = list(original[1:])
        if "--no-browser" not in command:
            command.append("--no-browser")
        os.execv(sys.executable, [sys.executable, *command])
