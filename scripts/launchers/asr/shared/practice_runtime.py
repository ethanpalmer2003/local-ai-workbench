"""Speech workspace policy on the generic owned-service lifecycle."""

import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config.models.catalog import models_for
from scripts.launchers import launch_util
from scripts.launchers import launcher_config as cfg
from scripts.launchers.asr import selector
from scripts.launchers.asr.shared import practice_models
from scripts.launchers.asr.shared.practice_selection import Selection
from scripts.launchers.audiocpp import asr, model_management
from scripts.launchers.llamacpp import chat_models
from scripts.launchers.runtime.execution_context import ExecutionContext
from scripts.launchers.shared.services import native
from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle

# The workspace relays every speech request to the AudioCpp proxy, which owns the engine, the tone
#   and voice transforms, and the per-model defaults. Nothing else serves TTS.
PROXY_COMMAND = [sys.executable, "-m", "scripts.launchers.audiocpp.audiocpp_proxy"]


def _video_model_name() -> str:
    """Short name of the active ComfyUI video model, for lifecycle reporting."""
    active = next(
        (
            row
            for row in models_for("video")
            if row.in_use and row.group == "comfyui" and (row.filename or "").startswith("unet/")
        ),
        None,
    )
    return active.label.split("/", 1)[-1] if active else "LTX 2.5"


def start_tts_proxy() -> subprocess.Popen[Any] | None:
    """The one TTS service: reuse a healthy proxy, otherwise start it."""
    port = cfg.AUDIOCPP_SERVICE.port
    return native.start_server(
        PROXY_COMMAND,
        [Path(cfg.__file__), project_cfg.AUDIOCPP_SERVER_EXE],
        port,
        "AudioCpp TTS",
        lambda: launch_util.port_listening(port),
        lambda: native.matches(PROXY_COMMAND),
        component_key="audiocpp",
        cwd=str(project_cfg.BASE_DIR),
    )


class PracticeRuntime:
    def __init__(
        self,
        controls: Selection,
        start_chat: Callable[[str], Any],
        context: ExecutionContext,
        no_tts: bool = False,
        start_image: Callable[[], Any] | None = None,
        image_mode: str = "on-demand",
        start_comfyui: Callable[[], Any] | None = None,
    ):
        self.controls, self.start_chat, self.context = controls, start_chat, context
        self.no_tts = no_tts
        self.start_image = start_image
        self.image_mode = image_mode
        self.start_comfyui = start_comfyui
        folder = project_cfg.component("asr/shared").logs_dir
        folder.mkdir(parents=True, exist_ok=True)
        self.log = folder / f"practice-lifecycle-{time.time_ns()}.jsonl"
        self.lifecycle = self.build()
        if self.controls.error:
            print(f"[INFO] Saved speech selection refreshed: {self.controls.error}", flush=True)
            self.persist()
        self.preload_image()

    def save(self, event):
        with self.log.open("a", encoding="utf-8") as file:
            file.write(
                json.dumps(
                    {
                        **event,
                        "execution_context": self.context,
                        "asr_model": self.controls.engine.value,
                        "tts_model": self.controls.tts,
                        "llm_model": str(self.llm_path()),
                        "image_model": self.lifecycle.models.get("image"),
                    }
                )
                + "\n"
            )

    def audio_service(self, shared: bool):
        config: dict[str, Any] = (
            asr.speech_config(cfg.AUDIOCPP_VAD.server_port, self.controls.engine.value)
            if shared
            else {"backend": "vulkan", "threads": cfg.AUDIOCPP_SPEECH.threads, "models": [practice_models.tts_spec()]}
        )
        port = cfg.AUDIOCPP_VAD.server_port if shared else cfg.AUDIOCPP_SERVICE.internal_port
        specs = {"asr": config["models"][0], "tts": config["models"][-1]}
        url = f"http://127.0.0.1:{port}"
        return Service(
            lambda: model_management.start(config, port),
            lambda stage: model_management.post(url, "load", specs[stage]),
            lambda stage: model_management.post(url, "unload", {"id": specs[stage]["id"]}),
        )

    def build(self):
        engine = self.controls.engine
        shared = engine in cfg.AUDIOCPP_ASR_ENGINES
        gemma = self.shares_gemma()
        services = {
            "audio": self.audio_service(shared),
            "asr": Service(lambda: selector.backend(engine).start()),
            "llm": Service(lambda: self.start_chat(self.controls.llm)),
            "tts": Service(start_tts_proxy),
        }
        groups = {"asr": "audio" if shared else "asr", "tts": "tts", "llm": "asr" if gemma else "llm"}
        models = {"asr": selector.model(engine).name, "tts": self.controls.tts, "llm": self.llm_path().name}
        image_off = getattr(self, "image_mode", "on-demand") == "off"
        start_image = self.start_image
        if start_image is not None and not image_off:
            services["image"] = Service(start_image)
            groups["image"] = "image"
            models["image"] = cfg.SDCPP_SERVICE.model
        start_comfyui = getattr(self, "start_comfyui", None)
        if start_comfyui is not None and not image_off:
            services["comfyui"] = Service(start_comfyui)
            groups["comfyui"] = "comfyui"
            models["comfyui"] = _video_model_name()
        return ServiceLifecycle(services, groups, self.save, models)

    def preload_image(self):
        """Permanent image mode: load generation services alongside the workspace instead of on first request."""
        if getattr(self, "image_mode", "on-demand") != "with":
            return
        for stage in ("image", "comfyui"):
            if stage in self.lifecycle.groups:
                self.lifecycle.ensure(stage)

    def stage_for(self, method, path):
        # Backend info reads boot the native UI before any chat POST, so they load the chat stage too.
        if path in ("/props", "/v1/models", "/slots") or path.startswith("/slots/"):
            return "llm"
        if method != "POST":
            return None
        if path in ("/v1/audio/transcriptions", "/api/extra/transcribe", "/asr/live/start"):
            return "asr"
        if path == "/v1/audio/speech":
            if self.no_tts:
                raise RuntimeError("TTS is disabled by --no-tts")
            return "tts"
        if path in ("/v1/chat/completions", "/completion", "/v1/completions"):
            return "llm"
        if (
            path == "/v1/images/generations"
            and getattr(self, "start_image", None) is not None
            and getattr(self, "image_mode", "on-demand") != "off"
        ):
            return "image"
        return None

    def load(self, stage):
        if stage == "tts" and self.no_tts:
            raise ValueError("TTS is disabled by --no-tts")
        self.lifecycle.ensure(stage)

    def comfyui_url(self):
        if getattr(self, "start_comfyui", None) is None or getattr(self, "image_mode", "on-demand") == "off":
            return None
        return f"http://127.0.0.1:{cfg.COMFYUI_PORT}"

    def image_url(self):
        if getattr(self, "start_image", None) is None or getattr(self, "image_mode", "on-demand") == "off":
            return None
        return f"http://127.0.0.1:{cfg.SDCPP_SERVICE.port}"

    def speech_url(self):
        # one TTS route for the practice turns and the test view: the AudioCpp proxy
        return f"http://127.0.0.1:{cfg.AUDIOCPP_SERVICE.port}"

    def llm_path(self):
        return chat_models.path(self.controls.llm)

    def shares_gemma(self):
        return self.controls.engine == cfg.AsrStartupEngine.GEMMA_AUDIO and self.llm_path() == cfg.GEMMA_AUDIO_ASR.model

    def chat_url(self):
        return (
            selector.backend(self.controls.engine).url()
            if self.shares_gemma()
            else f"http://127.0.0.1:{cfg.LLAMACPP_PRACTICE.internal_port}"
        )

    def snapshot(self):
        return {
            **self.lifecycle.snapshot(),
            "models": dict(self.lifecycle.models),
            "log": str(self.log),
            "on_demand": True,
        }

    def select(self, value: dict[str, Any], before_change: Callable[[], None] = lambda: None):
        selected = self.controls.select(value)
        try:
            with self.lifecycle.lock:
                if self.lifecycle.active:
                    raise RuntimeError("Wait for model requests before switching")
                before_change()
                self.lifecycle.close()
                self.controls.engine = cfg.AsrStartupEngine(selected["asr"])
                self.controls.tts = selected["tts"]
                self.controls.llm = selected.get("llm", self.controls.llm)
                practice_models.active_tts_id = self.controls.tts
                self.lifecycle = self.build()
                self.preload_image()
                self.controls.error = None
                self.persist()
        finally:
            self.controls.pending = None
        return self.controls.catalog()

    def persist(self):
        state = project_cfg.component("asr/shared").state_dir / "practice_models.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(
            json.dumps({"asr": self.controls.engine.value, "tts": self.controls.tts, "llm": self.controls.llm}),
            encoding="utf-8",
        )

    def close(self):
        self.lifecycle.close()
