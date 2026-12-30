"""Language practice with llama.cpp chat and independent ASR/TTS services."""

import os
import subprocess
import sys
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.shared import contexts
from scripts.launchers import launch_util
from scripts.launchers.llamacpp import chat_models
from scripts.launchers.shared.services import native
from scripts.launchers.speech.asr.llamacpp import gemma_audio
from scripts.launchers.speech.asr.shared import practice_models
from scripts.launchers.speech.both.audiocpp import model_management
from scripts.shared.platform import api as platform_api
from scripts.shared.wait import http_ready


def chat_command(model_id: str | None = None, *, device: str | None = None) -> list[str]:
    """practice chat runs at its own tier, not the ASR backend's lite context."""
    command = gemma_audio.command(device=device)
    command[command.index("-m") + 1] = str(chat_models.path(model_id))
    index = command.index("--mmproj")
    del command[index : index + 2]
    command[command.index("--port") + 1] = str(speech_cfg.LLAMACPP_PRACTICE.internal_port)
    command[command.index("--alias") + 1] = "speech-workspace-chat"
    command[command.index("-c") + 1] = str(contexts.PRACTICE)
    command.extend(["--reasoning", "off", "--reasoning-budget", "0", "--no-reasoning-preserve"])
    return command


def start_chat(model_id: str | None = None) -> subprocess.Popen[Any] | None:
    if launch_util.llama_server_running():
        print("[INFO] Existing coding llama.cpp session retained; language practice uses its own port")
    command = chat_command(model_id)
    url = f"http://127.0.0.1:{speech_cfg.LLAMACPP_PRACTICE.internal_port}"
    return native.start_server(
        command,
        (speech_cfg.GEMMA_AUDIO_ASR.exe, chat_models.path(model_id)),
        speech_cfg.LLAMACPP_PRACTICE.internal_port,
        "Practice chat",
        lambda: http_ready(url + "/health", strict=True),
        lambda: native.matches(command),
        component_key="llamacpp",
    )


def start_image():
    """The one image service: reuse a healthy sd.cpp proxy, otherwise start it."""
    port = base_cfg.SDCPP_SERVICE.port
    command = [sys.executable, "-m", "scripts.launchers.sdcpp.proxy"]
    proxy = project_cfg.component("sdcpp").launcher_dir / "proxy.py"
    server = base_cfg.SDCPP_BUILDS[base_cfg.SDCPP_SERVICE.build] / project_cfg.exe_name("sd-server")
    return native.start_server(
        command,
        (proxy, server),
        port,
        "SdCpp image",
        lambda: launch_util.port_listening(port),
        lambda: native.matches(command) or native.lazy_proxy_running(port),
        component_key="sdcpp",
        cwd=str(project_cfg.BASE_DIR),
    )


def start_comfyui(port: int | None = None):
    """The ComfyUI service: reuse a healthy server, otherwise start it headless on its port."""
    target = base_cfg.COMFYUI_PORT if port is None else port
    if port is None and native.lazy_proxy_running(target):
        return None
    comfy = project_cfg.COMFYUI_ROCM_DIR
    candidates = (
        comfy / "python_env" / project_cfg.exe_name("python"),
        comfy / "python_env" / "bin" / project_cfg.exe_name("python"),
        comfy / "venv" / platform_api.VENV_DIRECTORY_NAME / project_cfg.exe_name("python"),
    )
    python = next((candidate for candidate in candidates if candidate.is_file()), None)
    if python is None:
        raise FileNotFoundError(f"ComfyUI python missing under {comfy}")
    env = dict(os.environ)
    venv_bin = python.parent / platform_api.VENV_DIRECTORY_NAME
    env["PATH"] = str(python.parent) + os.pathsep + str(venv_bin) + os.pathsep + env.get("PATH", "")
    env["PYTORCH_TUNABLEOP_CACHE_DIR"] = str(comfy / "tunableop-cache")
    env["TRITON_CACHE_DIR"] = str(comfy / "triton-cache")
    subprocess.run([str(python), "-m", "rocm_sdk", "init"], cwd=str(comfy), env=env, capture_output=True, check=True)
    sdk = subprocess.check_output(
        [str(python), "-m", "rocm_sdk", "path", "--root"], cwd=str(comfy), env=env, text=True
    ).strip()
    env.update(HIP_PATH=sdk, ROCM_PATH=sdk)
    command = [str(python), "main.py", "--listen", "127.0.0.1", "--port", str(target), "--disable-auto-launch"]
    return native.start_server(
        command,
        (comfy / "main.py", python),
        target,
        "ComfyUI",
        lambda: launch_util.port_listening(target),
        lambda: native.matches(command),
        env=env,
        component_key="comfyui",
        cwd=str(comfy),
    )


def _start_tts(audio_service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None):
    """Legacy opt-in smoke entry. Production stages use the lifecycle manager."""
    selected = speech_cfg.AUDIOCPP_SERVICE if audio_service is None else audio_service
    return model_management.start(
        {"backend": "vulkan", "threads": speech_cfg.AUDIOCPP_SPEECH.threads, "models": [practice_models.tts_spec()]},
        selected.internal_port,
    )
