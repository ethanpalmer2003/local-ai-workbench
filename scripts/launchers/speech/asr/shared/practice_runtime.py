"""Speech workspace policy on the generic owned-service lifecycle.

The workspace relays every speech request to the AudioCpp proxy, which covers the engine, the tone
  and voice transforms, and the per-model defaults. Nothing else serves TTS.
"""

import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.launcher_profiles import default_videogen_model
from scripts.config.models import api as model_cfg
from scripts.config.shared import contexts
from scripts.launchers import launch_util
from scripts.launchers.llamacpp import chat_models
from scripts.launchers.runtime.gpu_memory import get_adapter_snapshot, get_gpu_memory_snapshot
from scripts.launchers.shared.services import native
from scripts.launchers.shared.services.service_lifecycle import Service, ServiceLifecycle
from scripts.launchers.shared.services.vram_estimate import file_estimate_mb, gguf_estimate_mb
from scripts.launchers.speech.asr import selector
from scripts.launchers.speech.asr.shared import practice_models
from scripts.launchers.speech.asr.shared.practice_selection import Selection
from scripts.launchers.speech.both.audiocpp import asr, model_management
from scripts.shared.execution_context import ExecutionContext
from scripts.shared.io import atomic

PROXY_COMMAND = [sys.executable, "-m", "scripts.launchers.speech.both.audiocpp.audiocpp_proxy"]

SERVICE_AUDIOCPP = "audiocpp"
AUDIOCPP_PROXY_PROCESS = "audiocpp-proxy"
SERVICE_ASR_ENGINE = "asr-engine"
SERVICE_LLAMACPP = "llamacpp"
SERVICE_SDCPP = "sdcpp"
SERVICE_COMFYUI = "comfyui"
LIFECYCLE_SERVICE_OWNERS = frozenset(
    {SERVICE_AUDIOCPP, SERVICE_ASR_ENGINE, SERVICE_LLAMACPP, SERVICE_SDCPP, SERVICE_COMFYUI}
)


def service_owners(
    *, shared: bool, gemma: bool, image: bool = False, videogen: bool = False, processes: bool = False
) -> dict[str, str]:
    """Map request stages to backend service owners, or to process keys for lifecycle groups.

    Owner names describe backend services. proxies and native servers belong to the same owner.
    Shared AudioCpp ASR and TTS belong to AudioCpp, while a Gemma LLM reuses the ASR engine.
    """
    owners = {
        "asr": SERVICE_AUDIOCPP if shared else SERVICE_ASR_ENGINE,
        "tts": AUDIOCPP_PROXY_PROCESS if processes else SERVICE_AUDIOCPP,
        "llm": SERVICE_ASR_ENGINE if gemma else SERVICE_LLAMACPP,
    }
    if image:
        owners["image"] = SERVICE_SDCPP
    if videogen:
        owners["videogen"] = SERVICE_COMFYUI
    return owners


def _adapter_vram() -> tuple[float, float | None] | None:
    snapshot = get_adapter_snapshot() or get_gpu_memory_snapshot()
    if snapshot is None:
        return None
    return snapshot.used_mb, snapshot.total_mb


def _unet_videogen_model() -> model_cfg.ModelDownload | None:
    return model_cfg.first_by_filename_prefix("videogen", "unet/")


def _start_tts_proxy() -> subprocess.Popen[Any] | None:
    """The one TTS service: reuse a healthy proxy, otherwise start it."""
    port = speech_cfg.AUDIOCPP_SERVICE.port
    return native.start_server(
        PROXY_COMMAND,
        [
            Path(base_cfg.__file__),
            Path(profile_cfg.__file__),
            Path(speech_cfg.__file__),
            project_cfg.AUDIOCPP_SERVER_EXE,
        ],
        port,
        "AudioCpp TTS",
        lambda: launch_util.port_listening(port),
        lambda: native.matches(PROXY_COMMAND) or native.lazy_proxy_running(port),
        component_key="speech/both/audiocpp",
        cwd=str(project_cfg.BASE_DIR),
    )


class PracticeRuntime:
    load_image: Callable[[], None] | None = None

    def __init__(
        self,
        controls: Selection,
        start_chat: Callable[[str], Any],
        context: ExecutionContext,
        no_tts: bool = False,
        start_image: Callable[[], Any] | None = None,
        start_comfyui: Callable[[], Any] | None = None,
        load_image: Callable[[], None] | None = None,
    ):
        self.controls, self.start_chat, self.context = controls, start_chat, context
        self.no_tts = no_tts
        self.start_image = start_image
        self.start_comfyui = start_comfyui
        self.load_image = load_image
        folder = project_cfg.component("speech/asr/shared").logs_dir
        folder.mkdir(parents=True, exist_ok=True)
        self.log = folder / f"practice-lifecycle-{time.time_ns()}.jsonl"
        self.lifecycle = self.build()
        if self.controls.error:
            print(f"[INFO] Saved speech selection refreshed: {self.controls.error}", flush=True)
            self.persist()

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
            asr.speech_config(speech_cfg.AUDIOCPP_VAD.server_port, self.controls.engine.value)
            if shared
            else {
                "backend": "vulkan",
                "threads": speech_cfg.AUDIOCPP_SPEECH.threads,
                "models": [practice_models.tts_spec()],
            }
        )
        port = speech_cfg.AUDIOCPP_VAD.server_port if shared else speech_cfg.AUDIOCPP_SERVICE.internal_port
        specs = {"asr": config["models"][0], "tts": config["models"][-1]}
        url = f"http://127.0.0.1:{port}"
        return Service(
            lambda: model_management.start(config, port),
            lambda stage: model_management.post(url, "load", specs[stage]),
            lambda stage: model_management.post(url, "unload", {"id": specs[stage]["id"]}),
        )

    def static_estimates(self, has_image: bool) -> dict[str, float]:
        """Initial VRAM requirements from model files and metadata. Replaced by measured deltas."""
        estimates: dict[str, float] = {}

        def add(stage: str, estimate: Callable[[], float]) -> None:
            try:
                value = estimate()
            except (OSError, KeyError, ValueError):
                return
            if value is not None:
                estimates[stage] = float(value)

        add("llm", lambda: gguf_estimate_mb(self.llm_path(), contexts.PRACTICE, kv_bytes_per_elem=1.0))
        add("asr", lambda: gguf_estimate_mb(selector.model(self.controls.engine), 0, compute_mib=512.0))
        add("tts", lambda: gguf_estimate_mb(Path(practice_models.tts_spec()["path"]), 0, compute_mib=512.0))
        if has_image:
            add("image", lambda: file_estimate_mb(Path(base_cfg.SDCPP_MODELS[str(base_cfg.SDCPP_SERVICE.model)])))
        video = _unet_videogen_model()
        if video is not None:
            add("videogen", lambda path=video.path: file_estimate_mb(path))
        return estimates

    def media_model(self, stage: str) -> str:
        """The selected image or video choice as the lifecycle reports it."""
        if stage == "image":
            if self.controls.image == "sdcpp":
                return base_cfg.SDCPP_SERVICE.model
            return profile_cfg.choice_label(self.controls.image, profile_cfg.IMAGE_CHOICES, self.controls.image)
        if self.controls.videogen == "comfyui-video":
            return default_videogen_model()
        return profile_cfg.choice_label(self.controls.videogen, profile_cfg.VIDEO_CHOICES, self.controls.videogen)

    def build(self, *, audio_service: Callable[[bool], Service] | None = None):
        engine = self.controls.engine
        shared = engine in profile_cfg.AUDIOCPP_ASR_ENGINES
        gemma = self.shares_gemma()
        audio_factory = self.audio_service if audio_service is None else audio_service
        services = {
            SERVICE_AUDIOCPP: audio_factory(shared),
            SERVICE_ASR_ENGINE: Service(lambda: selector.backend(engine).start()),
            SERVICE_LLAMACPP: Service(lambda: self.start_chat(self.controls.llm)),
            AUDIOCPP_PROXY_PROCESS: Service(_start_tts_proxy),
        }
        models = {"asr": selector.model(engine).name, "tts": self.controls.tts, "llm": self.llm_path().name}
        start_image = self.start_image
        if start_image is not None:
            load_image = self.load_image
            image_load = (lambda _stage: load_image()) if load_image is not None else None
            services[SERVICE_SDCPP] = Service(start_image, image_load)
            models["image"] = self.media_model("image")
        start_comfyui = getattr(self, "start_comfyui", None)
        if start_comfyui is not None:
            services[SERVICE_COMFYUI] = Service(start_comfyui)
            models["videogen"] = self.media_model("videogen")
        groups = service_owners(
            shared=shared,
            gemma=gemma,
            image=start_image is not None,
            videogen=start_comfyui is not None,
            processes=True,
        )
        owners = service_owners(
            shared=shared, gemma=gemma, image=start_image is not None, videogen=start_comfyui is not None
        )
        return ServiceLifecycle(
            services,
            groups,
            self.save,
            models,
            vram=_adapter_vram,
            estimates=self.static_estimates(start_image is not None),
            owners=owners,
        )

    def stage_for(self, method, path):
        """Backend info reads boot the native UI before any chat POST, so they load the chat stage too."""
        if path in ("/props", "/v1/models", "/slots") or path.startswith("/slots/"):
            return "llm"
        if method != "POST":
            return None
        if path in ("/v1/audio/transcriptions", "/api/extra/transcribe", "/asr/live/start") or (
            path.startswith("/asr/live/") and path.endswith("/stop")
        ):
            return "asr"
        if path == "/v1/audio/speech":
            if self.no_tts:
                raise RuntimeError("TTS is disabled by --no-tts")
            return "tts"
        if path in ("/v1/chat/completions", "/completion", "/v1/completions"):
            return "llm"
        if path == "/v1/images/generations" and getattr(self, "start_image", None) is not None:
            return "image"
        return None

    def load(self, stage):
        if stage == "tts" and self.no_tts:
            raise ValueError("TTS is disabled by --no-tts")
        self.lifecycle.ensure(stage)

    def video_url(self):
        if getattr(self, "start_comfyui", None) is None:
            return None
        return f"http://127.0.0.1:{base_cfg.COMFYUI_PORT}"

    def image_url(self):
        if getattr(self, "start_image", None) is None:
            return None
        return f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.port}"

    def speech_url(self):
        """one TTS route for the practice turns and the test view: the AudioCpp proxy."""
        return f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.port}"

    def llm_path(self):
        return chat_models.path(self.controls.llm)

    def shares_gemma(self):
        return (
            self.controls.engine == profile_cfg.AsrStartupEngine.GEMMA_AUDIO
            and self.llm_path() == speech_cfg.GEMMA_AUDIO_ASR.model
        )

    def chat_url(self):
        return (
            selector.backend(self.controls.engine).url()
            if self.shares_gemma()
            else f"http://127.0.0.1:{speech_cfg.LLAMACPP_PRACTICE.internal_port}"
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
                modes = dict(self.lifecycle.modes)
                priorities = dict(getattr(self.lifecycle, "priorities", {}))
                before_change()
                self.lifecycle.close()
                self.controls.engine = profile_cfg.AsrStartupEngine(selected["asr"])
                self.controls.tts = str(selected["tts"])
                self.controls.llm = selected.get("llm", self.controls.llm)
                if "image" in selected:
                    self.controls.image = str(selected["image"])
                if "videogen" in selected:
                    self.controls.videogen = str(selected["videogen"])
                practice_models.active_tts_id = self.controls.tts
                practice_models.active_llm_id = self.controls.llm
                self.lifecycle = self.build()
                for stage, mode in modes.items():
                    if stage in self.lifecycle.modes:
                        self.lifecycle.modes[stage] = "load-on-first" if mode == "preload" else mode
                for stage, priority in priorities.items():
                    if stage in self.lifecycle.priorities:
                        self.lifecycle.priorities[stage] = priority
                self.controls.error = None
                self.persist()
        finally:
            self.controls.pending = None
        return self.controls.catalog()

    def persist(self):
        state = project_cfg.component("speech/asr/shared").state_dir / "practice_models.json"
        atomic.write_text(
            state,
            json.dumps(
                {
                    "asr": self.controls.engine.value,
                    "tts": self.controls.tts,
                    "llm": self.controls.llm,
                    "image": self.controls.image,
                    "videogen": self.controls.videogen,
                }
            ),
        )

    def close(self):
        self.lifecycle.close()
