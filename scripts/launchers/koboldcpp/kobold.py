"""KoboldCpp chat, selected transcription engine, and configured audio/image proxies.

a backend this stack started: its label and the process it owns
"""

import argparse
import json
import subprocess
import time
from pathlib import Path
from threading import Thread
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import paths
from scripts.config import project_config as project_cfg
from scripts.launchers.asr import selector as transcription
from scripts.launchers.koboldcpp import external_llm, speech
from scripts.launchers.launch_util import backend_running, launch_module, launch_process, port_listening
from scripts.launchers.runtime.browser import open_browser
from scripts.shared.wait import http_ready, wait_ready

PROXY_SERVICES = [
    ("Audiocpp", "scripts.launchers.audiocpp.audiocpp_proxy", "AudioCpp Proxy", speech_cfg.AUDIOCPP_SERVICE),
    ("Sdcpp", "scripts.launchers.sdcpp.proxy", "SdCpp Proxy", base_cfg.SDCPP_SERVICE),
]

LOG_DIR = project_cfg.component("koboldcpp").logs_dir

Running = tuple[str, subprocess.Popen[Any]]


def model_overrides(usage_profile: str = "standalone") -> dict[str, Any]:
    if usage_profile not in profile_cfg.USAGE_PROFILES:
        raise ValueError(f"Unknown usage profile: {usage_profile}")
    options = dict(speech_cfg.KOBOLDCPP_MODEL_KCPPS_OVERRIDES.get(speech_cfg.KOBOLDCPP_SERVICE.model, {}))
    if usage_profile == "shared":
        options.update(speech_cfg.KOBOLDCPP_MODEL_SHARED_ARGS.get(speech_cfg.KOBOLDCPP_SERVICE.model, {}))
    return options


def _service_config() -> dict[str, Any]:
    base = json.loads(speech_cfg.KOBOLDCPP_SERVICE.config.read_text(encoding="utf-8"))
    if not isinstance(base, dict):
        raise ValueError("Expected a JSON object")
    if speech_cfg.KOBOLDCPP_SERVICE.streaming_ui and base.get("launch"):
        raise ValueError("Set launch to false in the native Kobold config when using the streaming UI.")
    return base


def _server_options(usage_profile: str, embedded_whisper: bool = False) -> dict[str, Any]:
    """Only the embedded engine loads Kobold's own Whisper model. Every other setting either owns.

    its own process or turns transcription off, so the flag is dropped and the config's empty
    whispermodel keeps the weight unloaded.
    """
    options = {**speech_cfg.KOBOLDCPP_KCPPS_ARGS, **model_overrides(usage_profile)}
    if (
        not embedded_whisper
        and speech_cfg.KOBOLDCPP_SERVICE.transcription_engine != profile_cfg.AsrStartupEngine.EMBEDDED
    ):
        options["whispermodel"] = None
    if speech_cfg.KOBOLDCPP_SERVICE.transcription_engine == profile_cfg.AsrStartupEngine.GEMMA_KOBOLD:
        if speech_cfg.kobold_chat_model_path() != speech_cfg.GEMMA_AUDIO_ASR.model:
            raise ValueError("Gemma audio needs the matching Gemma 4 E4B chat model")
        options["mmproj"] = str(speech_cfg.GEMMA_AUDIO_ASR.mmproj)
    if speech_cfg.KOBOLDCPP_ADMIN_PASSWORD:
        options["adminpassword"] = speech_cfg.KOBOLDCPP_ADMIN_PASSWORD
    return options


def _model_config(options: dict[str, Any], no_model: bool) -> Path:
    """the UI runs without weights. Llama.cpp serves the model."""
    if no_model:
        options.pop("model", None)
        return external_llm.no_model_config()
    options["model"] = str(speech_cfg.kobold_chat_model_path())
    return speech_cfg.KOBOLDCPP_SERVICE.config


def _override_arguments(options: dict[str, Any]) -> list[str]:
    command = []
    for name, value in options.items():
        if value is False:
            raise ValueError(f"Set {name}=false in the native Kobold config; no negative CLI override is available")
        if value is None or value == "":
            continue
        command.append("--" + name)
        if value is not True:
            command.extend(str(item) for item in (value if isinstance(value, (list, tuple)) else [value]))
    return command


def server_command(
    usage_profile: str = "standalone", no_model: bool = False, embedded_whisper: bool = False
) -> list[str]:
    """The Kobold command line. `embedded_whisper` loads Kobold's own Whisper model beside a separate engine."""
    _ = _service_config()
    options = _server_options(usage_profile, embedded_whisper)
    alias_port = options.pop("port_param", options.get("port"))
    if alias_port != options.get("port"):
        raise ValueError("Kobold port and port_param overrides must agree")
    config_path = _model_config(options, no_model)
    command = [str(speech_cfg.KOBOLDCPP_SERVICE.exe), "--config", str(paths.materialize(config_path))]
    if no_model:
        command.append("--nomodel")
    command.extend(_override_arguments(options))
    return command


def new_log_path(usage_profile: str = "standalone") -> Path:
    extra_args = model_overrides(usage_profile)
    tag_bits = "_".join(f"{k}{v}" for k, v in extra_args.items() if k in ("moecpu", "gpulayers", "overridetensors"))
    name = f"koboldcpp_{time.strftime('%Y%m%d-%H%M%S')}" + (f"_{tag_bits}" if tag_bits else "") + ".log"
    return LOG_DIR / name


def start_kobold(
    usage_profile: str = "standalone", no_model: bool = False, owned: bool = False
) -> tuple[subprocess.Popen[Any], Path, Path]:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = new_log_path(usage_profile)
    command = server_command(usage_profile, no_model)
    config_path = speech_cfg.KOBOLDCPP_SERVICE.config
    process = launch_process(
        command,
        title="KoboldCpp Server",
        cwd=str(project_cfg.SCRIPTS_DIR),
        kill_ports=None
        if transcription.external(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine) or speech.selected()
        else speech_cfg.KOBOLDCPP_PORT,
        report_vram=True,
        log_file=str(log_path),
        bind_job=owned,
    )
    return process, config_path, log_path


def print_summary(log_path: Path, usage_profile: str = "standalone") -> None:
    extra_args = model_overrides(usage_profile)
    print(f"[INFO] GPU profile: {usage_profile}")
    print(f"[INFO] Model:     {speech_cfg.KOBOLDCPP_SERVICE.model}")
    print(f"[INFO] GGUF:      {speech_cfg.kobold_chat_model_path().name}")
    print(f"[INFO] Context:   {speech_cfg.KOBOLDCPP_KCPPS_ARGS['contextsize']}")
    engine = speech_cfg.KOBOLDCPP_SERVICE.transcription_engine
    if engine is None:
        print("[INFO] STT:       off")
    elif transcription.external(engine):
        print(f"[INFO] STT:       {transcription.model(engine)} ({engine.value})")
    else:
        print(f"[INFO] Whisper:   {speech_cfg.KOBOLDCPP_KCPPS_ARGS['whispermodel']} (built-in)")
    print(f"[INFO] Speech:    {speech_cfg.KOBOLDCPP_SERVICE.speech_engine.value}")
    if speech.selected():
        backend = "CPU"
        if speech_cfg.KOBOLDCPP_SERVICE.transcription_engine == profile_cfg.AsrStartupEngine.AUDIOCPP:
            backend = "shared Vulkan"
        elif speech_cfg.KOBOLDCPP_SERVICE.transcription_engine in (
            profile_cfg.AsrStartupEngine.PARAKEET_STREAM,
            profile_cfg.AsrStartupEngine.NEMO,
            profile_cfg.AsrStartupEngine.SPEECHCPP,
            profile_cfg.AsrStartupEngine.WHISPER_VULKAN,
            profile_cfg.AsrStartupEngine.PARAKEET_V3,
        ):
            backend = "Vulkan"
        print(f"[INFO] TTS:       {speech.family()} on {backend}, {speech_cfg.AUDIOCPP_SPEECH.threads} threads")
    print(f"[INFO] Extra args: {extra_args or 'none'}")
    print(f"[INFO] Log:       {log_path}")
    audio_enabled = speech.selected() or speech_cfg.AUDIOCPP_SERVICE.enabled
    print(f"[INFO] Audiocpp:  {'on' if audio_enabled else 'off'}")
    print(f"[INFO] Sdcpp:     {'on' if base_cfg.SDCPP_SERVICE.enabled else 'off'}")


def open_streaming_ui() -> None:
    """Keep the original browser-storage origin. Wait for the proxied page.

    since the proxy health endpoint can answer before Kobold has loaded.
    """
    url = f"http://localhost:{speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port}{speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_path}"
    backend_url = f"http://127.0.0.1:{speech_cfg.KOBOLDCPP_KCPPS_ARGS['port']}/"
    print(f"[INFO] KoboldCpp Lite Proxy: {url}")
    try:
        wait_ready(
            lambda: http_ready(backend_url, strict=True) and http_ready(url, strict=True),
            120,
            label="KoboldCpp Lite Proxy page",
            interval=1,
        )
    except TimeoutError:
        print(f"[INFO] KoboldCpp Lite Proxy page not ready after 120s; open {url} once startup finishes")
        return
    open_browser(url)


def start_proxy_services(processes: list[tuple[str, subprocess.Popen[Any]]], usage_profile: str) -> None:
    """both AudioCpp recognizers load the practice TTS beside themselves, so speech shares them.

    DEPENDENT: kobold is a supervisor, so its exit (any reason)
      tears the children down via the job object. No manual kill
      loop needed
    """
    for name, script, title, service in PROXY_SERVICES:
        if name == "Audiocpp" and speech_cfg.KOBOLDCPP_SERVICE.transcription_engine in profile_cfg.AUDIOCPP_ASR_ENGINES:
            continue
        if name == "Audiocpp" and speech.selected():
            if backend_running(service.internal_port):
                raise RuntimeError("AudioCpp port is occupied; close the existing audio session first")
            processes.append(
                (
                    "AudioCpp TTS",
                    launch_process(
                        speech.audio_command(
                            service.internal_port,
                            backend="vulkan"
                            if speech_cfg.KOBOLDCPP_SERVICE.transcription_engine
                            in (
                                profile_cfg.AsrStartupEngine.PARAKEET_STREAM,
                                profile_cfg.AsrStartupEngine.NEMO,
                                profile_cfg.AsrStartupEngine.SPEECHCPP,
                                profile_cfg.AsrStartupEngine.WHISPER_VULKAN,
                                profile_cfg.AsrStartupEngine.PARAKEET_V3,
                            )
                            else "cpu",
                        ),
                        title="AudioCpp TTS",
                        cwd=str(project_cfg.AUDIOCPP_BIN_DIR),
                        env=speech.audio_environment(),
                    ),
                )
            )
            continue
        if service.enabled and service.mode == base_cfg.ServiceMode.PROXY:
            print(f"[INFO] Starting {name} proxy...")
            processes.append(
                (
                    name,
                    launch_module(
                        script,
                        title,
                        mode=base_cfg.ConsoleTerminalLaunchMode.SPLIT_DEPENDENT,
                        extra_args=["--usage-profile", usage_profile],
                    ),
                )
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=sorted(speech_cfg.KOBOLDCPP_MODELS), help="Select a configured chat model")
    parser.add_argument(
        "--speech-engine", choices=[engine.value for engine in profile_cfg.KoboldcppSpeechStartupEngine]
    )
    parser.add_argument("--practice-ui", action="store_true", help="Open the common language-practice interface")
    parser.add_argument("--transcription-engine", choices=[engine.value for engine in profile_cfg.AsrStartupEngine])
    parser.add_argument(
        "--with-image",
        action="store_true",
        default=profile_cfg.KOBOLD_CHAT.image == "with",
        help="Include sd.cpp using the shared GPU profile (default from the overlay's chat.image)",
    )
    parser.add_argument("--usage-profile", choices=profile_cfg.USAGE_PROFILES, default="shared")
    parser.add_argument(
        "--llm",
        choices=("kobold", "external"),
        default="kobold",
        help="external: KoboldCpp runs without weights and llama.cpp serves the model",
    )
    parser.add_argument(
        "--image-on-demand",
        action="store_true",
        default=profile_cfg.KOBOLD_CHAT.image == "on-demand",
        help="Keep Kobold loaded; swap TTS/Nova through native APIs (default from the overlay's chat.image)",
    )
    parser.add_argument(
        "--no-image", action="store_true", help="Start without image generation whatever the overlay says"
    )
    return parser


def apply_practice_ui(args: argparse.Namespace) -> None:
    """The practice page implies the practice stack. A named model or engine still wins."""
    speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_path = "/practice"
    if not args.model:
        speech_cfg.KOBOLDCPP_SERVICE.model = profile_cfg.LANGUAGE_PRACTICE.llm_model
    if not args.transcription_engine and profile_cfg.LANGUAGE_PRACTICE.asr_engine is not None:
        speech_cfg.KOBOLDCPP_SERVICE.transcription_engine = profile_cfg.LANGUAGE_PRACTICE.asr_engine


def apply_options(args: argparse.Namespace, parser: argparse.ArgumentParser) -> bool:
    """Fold the flags into service settings and return whether the LLM runs externally."""
    if args.practice_ui:
        apply_practice_ui(args)
    if args.model:
        speech_cfg.KOBOLDCPP_SERVICE.model = args.model
    if args.speech_engine:
        speech_cfg.KOBOLDCPP_SERVICE.speech_engine = profile_cfg.KoboldcppSpeechStartupEngine(args.speech_engine)
    if args.transcription_engine:
        speech_cfg.KOBOLDCPP_SERVICE.transcription_engine = profile_cfg.AsrStartupEngine(args.transcription_engine)
    if transcription.external(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine) and (
        not speech_cfg.KOBOLDCPP_SERVICE.streaming_ui or args.image_on_demand
    ):
        parser.error("External transcription requires the Lite proxy and the normal language-practice lifecycle")
    if speech.selected() and args.image_on_demand:
        parser.error("An AudioCpp speech profile uses its own lifecycle; omit --image-on-demand")
    external = args.llm == "external"
    if external and not speech_cfg.KOBOLDCPP_SERVICE.streaming_ui:
        parser.error("External LLM needs the Lite proxy so the page can point at llama.cpp")
    if external and args.image_on_demand:
        parser.error("External LLM uses the normal lifecycle; omit --image-on-demand")
    return external


def check_profile_ports() -> None:
    """Refuse an occupied port instead of starting a second session on the same profile."""
    if not (speech.selected() or transcription.external(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine)):
        return
    ports = [speech_cfg.KOBOLDCPP_PORT]
    if speech_cfg.KOBOLDCPP_SERVICE.streaming_ui:
        ports.append(speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port)
    if speech.selected() and speech_cfg.KOBOLDCPP_SERVICE.transcription_engine not in profile_cfg.AUDIOCPP_ASR_ENGINES:
        ports.append(speech_cfg.AUDIOCPP_SERVICE.internal_port)
    occupied = [port for port in ports if backend_running(port) or port_listening(port)]
    if occupied:
        raise RuntimeError(f"Kobold profile ports are occupied: {occupied}; close the existing session first")


def start_lite_proxy(external: bool) -> subprocess.Popen[Any]:
    proxy_args = ["--speech-engine", speech_cfg.KOBOLDCPP_SERVICE.speech_engine.value]
    if speech_cfg.KOBOLDCPP_SERVICE.transcription_engine is not None:
        proxy_args += ["--transcription-engine", speech_cfg.KOBOLDCPP_SERVICE.transcription_engine.value]
    if external:
        proxy_args += ["--external-endpoint", external_llm.base_url(), "--external-model", external_llm.ALIAS]
    return launch_module(
        "scripts.launchers.koboldcpp.kobold_lite",
        "KoboldCpp Lite Proxy",
        mode=base_cfg.ConsoleTerminalLaunchMode.SPLIT_DEPENDENT,
        extra_args=proxy_args,
    )


def start_stack(external: bool, usage_profile: str) -> tuple[list[Running], Path]:
    processes: list[Running] = []
    if transcription.external(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine):
        asr_process = transcription.backend(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine).start()
        if asr_process is not None:
            processes.append(("Transcription", asr_process))
    process, _, log_path = start_kobold(usage_profile, no_model=external)
    processes.append(("KoboldCpp Server", process))
    if external:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        processes.insert(
            0, ("llama.cpp", external_llm.start(LOG_DIR / f"llamacpp_external_{time.strftime('%Y%m%d-%H%M%S')}.log"))
        )
    if speech_cfg.KOBOLDCPP_SERVICE.streaming_ui and not backend_running(
        speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port
    ):
        processes.append(("Streaming Lite", start_lite_proxy(external)))
    start_proxy_services(processes, usage_profile)
    return processes, log_path


def supervise(processes: list[tuple[str, subprocess.Popen[Any]]]) -> None:
    """Block while the stack runs. A stopped dependency ends the session."""
    while processes:
        time.sleep(2)
        for name, process in processes[:]:
            if process.poll() is None:
                continue
            processes.remove((name, process))
            if name == "KoboldCpp Server":
                return
            if name == "Transcription":
                raise RuntimeError("Transcription server stopped; close this session and relaunch language practice")
            if name == "llama.cpp":
                raise RuntimeError("llama.cpp server stopped; close this session and relaunch")


def fold_image_flags(args: argparse.Namespace) -> None:
    """--no-image clears whatever the overlay default or another flag selected."""
    if args.no_image:
        args.with_image = args.image_on_demand = False


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    fold_image_flags(args)
    external = apply_options(args, parser)
    if args.image_on_demand:
        from scripts.launchers.runtime.image_on_demand import run

        run(
            lambda: start_kobold("standalone")[0],
            open_streaming_ui if speech_cfg.KOBOLDCPP_SERVICE.streaming_ui else None,
        )
        return
    if args.with_image:
        base_cfg.SDCPP_SERVICE.enabled = True
    check_profile_ports()
    try:
        processes, log_path = start_stack(external, args.usage_profile)
        print_summary(log_path, args.usage_profile)
        if speech_cfg.KOBOLDCPP_SERVICE.streaming_ui:
            Thread(target=open_streaming_ui, daemon=True).start()
        supervise(processes)
    except KeyboardInterrupt:
        print("\n[INFO] Stopping...")


if __name__ == "__main__":
    main()
