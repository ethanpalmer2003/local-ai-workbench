"""KoboldCpp chat, selected transcription engine, and configured audio/image proxies.

a backend this stack started: its label
and the process it covers
"""

import argparse
import json
import subprocess
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from threading import Thread
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import paths
from scripts.config import project_config as project_cfg
from scripts.launchers.koboldcpp import external_llm, speech
from scripts.launchers.launch_util import backend_running, launch_module, launch_process, port_listening
from scripts.launchers.runtime.browser import open_browser
from scripts.launchers.speech.asr import selector as transcription
from scripts.shared.wait import http_ready, wait_ready

PROXY_SERVICES = [
    (
        "Audiocpp",
        "scripts.launchers.speech.both.audiocpp.audiocpp_proxy",
        "AudioCpp Proxy",
        speech_cfg.AUDIOCPP_SERVICE,
    ),
    ("Sdcpp", "scripts.launchers.sdcpp.proxy", "SdCpp Proxy", base_cfg.SDCPP_SERVICE),
]

LOG_DIR = project_cfg.component("koboldcpp").logs_dir

Running = tuple[str, subprocess.Popen[Any]]


def model_overrides(
    usage_profile: str = "standalone", *, service: speech_cfg.KoboldcppStartupServiceSettings | None = None
) -> dict[str, Any]:
    if usage_profile not in profile_cfg.USAGE_PROFILES:
        raise ValueError(f"Unknown usage profile: {usage_profile}")
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    options = dict(speech_cfg.KOBOLDCPP_MODEL_KCPPS_OVERRIDES.get(selected.model, {}))
    if usage_profile == "shared":
        options.update(speech_cfg.KOBOLDCPP_MODEL_SHARED_ARGS.get(selected.model, {}))
    return options


def _service_config(service: speech_cfg.KoboldcppStartupServiceSettings | None = None) -> dict[str, Any]:
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    base = json.loads(selected.config.read_text(encoding="utf-8"))
    if not isinstance(base, dict):
        raise ValueError("Expected a JSON object")
    if selected.streaming_ui and base.get("launch"):
        raise ValueError("Set launch to false in the native Kobold config when using the streaming UI.")
    return base


def _server_options(
    usage_profile: str,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    *,
    admin_password: str | None = None,
    kcpps_args: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """KoboldCpp covers no Whisper model here, so the config's empty whispermodel keeps it unloaded."""
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    base = speech_cfg.KOBOLDCPP_KCPPS_ARGS if kcpps_args is None else kcpps_args
    options = {**base, **model_overrides(usage_profile, service=selected)}
    options.pop("whispermodel", None)
    password = speech_cfg.KOBOLDCPP_ADMIN_PASSWORD if admin_password is None else admin_password
    if password:
        options["adminpassword"] = password
    return options


def _model_config(
    options: dict[str, Any], no_model: bool, service: speech_cfg.KoboldcppStartupServiceSettings | None = None
) -> Path:
    """the UI runs without weights. Llama.cpp serves the model."""
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    if no_model:
        options.pop("model", None)
        return external_llm.no_model_config()
    options["model"] = str(speech_cfg.kobold_chat_model_path(selected.model))
    return selected.config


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
    usage_profile: str = "standalone",
    no_model: bool = False,
    *,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    generated_root: Path | None = None,
    admin_password: str | None = None,
    kcpps_args: Mapping[str, Any] | None = None,
) -> list[str]:
    """The Kobold command line with its own Whisper weight left unloaded."""
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    _ = _service_config(selected)
    options = _server_options(usage_profile, selected, admin_password=admin_password, kcpps_args=kcpps_args)
    alias_port = options.pop("port_param", options.get("port"))
    if alias_port != options.get("port"):
        raise ValueError("Kobold port and port_param overrides must agree")
    config_path = _model_config(options, no_model, selected)
    command = [str(selected.exe), "--config", str(paths.materialize(config_path, root=generated_root))]
    if no_model:
        command.append("--nomodel")
    command.extend(_override_arguments(options))
    return command


def _new_log_path(
    usage_profile: str = "standalone",
    *,
    log_dir: Path | None = None,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
) -> Path:
    extra_args = model_overrides(usage_profile, service=service)
    tag_bits = "_".join(f"{k}{v}" for k, v in extra_args.items() if k in ("moecpu", "gpulayers", "overridetensors"))
    name = f"koboldcpp_{time.strftime('%Y%m%d-%H%M%S')}" + (f"_{tag_bits}" if tag_bits else "") + ".log"
    directory = LOG_DIR if log_dir is None else log_dir
    return directory / name


def _start_kobold(
    usage_profile: str = "standalone",
    no_model: bool = False,
    owned: bool = False,
    *,
    log_dir: Path | None = None,
    generated_root: Path | None = None,
    launch_process_fn: Callable[..., Any] | None = None,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
) -> tuple[subprocess.Popen[Any], Path, Path]:
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    directory = LOG_DIR if log_dir is None else log_dir
    directory.mkdir(parents=True, exist_ok=True)
    log_path = _new_log_path(usage_profile, log_dir=directory, service=selected)
    command = server_command(usage_profile, no_model, service=selected, generated_root=generated_root)
    config_path = selected.config
    kill_ports = (
        None
        if transcription.external(selected.transcription_engine) or speech.selected(selected)
        else speech_cfg.KOBOLDCPP_PORT
    )
    launch = launch_process if launch_process_fn is None else launch_process_fn
    process = launch(
        command,
        title="KoboldCpp Server",
        cwd=str(project_cfg.SCRIPTS_DIR),
        kill_ports=kill_ports,
        report_vram=True,
        log_file=str(log_path),
        bind_job=owned,
    )
    return process, config_path, log_path


def _services(
    service: speech_cfg.KoboldcppStartupServiceSettings | None,
    audio_service: speech_cfg.AudiocppStartupRequestServiceSettings | None,
    image_service: base_cfg.SdcppStartupRequestServiceSettings | None,
) -> tuple[
    speech_cfg.KoboldcppStartupServiceSettings,
    speech_cfg.AudiocppStartupRequestServiceSettings,
    base_cfg.SdcppStartupRequestServiceSettings,
]:
    """Resolve the three launcher service settings, falling back to the module defaults."""
    return (
        speech_cfg.KOBOLDCPP_SERVICE if service is None else service,
        speech_cfg.AUDIOCPP_SERVICE if audio_service is None else audio_service,
        base_cfg.SDCPP_SERVICE if image_service is None else image_service,
    )


def _print_summary(
    log_path: Path,
    usage_profile: str = "standalone",
    *,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    audio_service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None,
    image_service: base_cfg.SdcppStartupRequestServiceSettings | None = None,
) -> None:
    selected, audio, image = _services(service, audio_service, image_service)
    extra_args = model_overrides(usage_profile, service=selected)
    print(f"[INFO] GPU profile: {usage_profile}")
    print(f"[INFO] Model:     {selected.model}")
    print(f"[INFO] GGUF:      {speech_cfg.kobold_chat_model_path(selected.model).name}")
    print(f"[INFO] Context:   {speech_cfg.KOBOLDCPP_KCPPS_ARGS['contextsize']}")
    engine = selected.transcription_engine
    if engine is None:
        print("[INFO] STT:       off")
    else:
        print(f"[INFO] STT:       {transcription.model(engine)} ({engine.value})")
    print(f"[INFO] Speech:    {selected.speech_engine.value}")
    if speech.selected(selected):
        backend = "CPU"
        if selected.transcription_engine == profile_cfg.AsrStartupEngine.AUDIOCPP:
            backend = "shared Vulkan"
        elif selected.transcription_engine in (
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
    audio_enabled = speech.selected(selected) or audio.enabled
    print(f"[INFO] Audiocpp:  {'on' if audio_enabled else 'off'}")
    print(f"[INFO] Sdcpp:     {'on' if image.enabled else 'off'}")


def _open_streaming_ui(
    process: subprocess.Popen[Any] | None = None,
    *,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    probe: Callable[..., bool] | None = None,
    browser: Callable[[str], object] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    timeout: float = 120,
) -> None:
    """Keep the original browser-storage origin. Wait for the proxied page.

    since the proxy health endpoint can answer
    before Kobold has loaded.
    """
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    url = f"http://localhost:{selected.streaming_ui_port}{selected.streaming_ui_path}"
    backend_url = f"http://127.0.0.1:{speech_cfg.KOBOLDCPP_KCPPS_ARGS['port']}/"
    check = http_ready if probe is None else probe
    print(f"[INFO] KoboldCpp Lite Proxy: {url}")
    try:
        wait_ready(
            lambda: check(backend_url, strict=True) and check(url, strict=True),
            timeout,
            label="KoboldCpp Lite Proxy page",
            process=process,
            interval=1,
            sleep=sleep_fn,
        )
    except TimeoutError:
        print(f"[INFO] KoboldCpp Lite Proxy page not ready after 120s; open {url} once startup finishes")
        return
    open_url = open_browser if browser is None else browser
    open_url(url)


def _start_proxy_services(
    processes: list[tuple[str, subprocess.Popen[Any]]],
    usage_profile: str,
    *,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    audio_service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None,
    image_service: base_cfg.SdcppStartupRequestServiceSettings | None = None,
    launch_process_fn: Callable[..., Any] | None = None,
    launch_module_fn: Callable[..., Any] | None = None,
) -> None:
    """both AudioCpp recognizers load the practice TTS beside themselves, so speech shares them.

    DEPENDENT: kobold is a supervisor, so its exit (any reason)
      tears the children down via the job object. No manual kill
      loop needed
    """
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    audio = speech_cfg.AUDIOCPP_SERVICE if audio_service is None else audio_service
    image = base_cfg.SDCPP_SERVICE if image_service is None else image_service
    launch = launch_process if launch_process_fn is None else launch_process_fn
    start_module = launch_module if launch_module_fn is None else launch_module_fn
    for name, script, title, _configured in PROXY_SERVICES:
        active = audio if name == "Audiocpp" else image
        if name == "Audiocpp" and selected.transcription_engine in profile_cfg.AUDIOCPP_ASR_ENGINES:
            continue
        if name == "Audiocpp" and speech.selected(selected):
            if backend_running(active.internal_port):
                raise RuntimeError("AudioCpp port is occupied; close the existing audio session first")
            processes.append(
                (
                    "AudioCpp TTS",
                    launch(
                        speech.audio_command(
                            active.internal_port,
                            backend="vulkan"
                            if selected.transcription_engine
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
        if active.enabled and active.mode == base_cfg.ServiceMode.PROXY:
            print(f"[INFO] Starting {name} proxy...")
            processes.append(
                (
                    name,
                    start_module(
                        script,
                        title,
                        mode=base_cfg.ConsoleTerminalLaunchMode.SPLIT_DEPENDENT,
                        extra_args=["--usage-profile", usage_profile],
                    ),
                )
            )


def _build_parser(chat: profile_cfg.SpeechWorkflowDefaults | None = None) -> argparse.ArgumentParser:
    profile = profile_cfg.KOBOLD_CHAT if chat is None else chat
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
        default=profile.image == "with",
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
        default=profile.image == "on-demand",
        help="Keep Kobold loaded. Swap TTS/Nova through native APIs (default from the overlay's chat.image).",
    )
    parser.add_argument(
        "--no-image", action="store_true", help="Start without image generation whatever the overlay says"
    )
    return parser


def _apply_practice_ui(
    args: argparse.Namespace, service: speech_cfg.KoboldcppStartupServiceSettings | None = None
) -> None:
    """The practice page implies the practice stack. A named model or engine still wins."""
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    selected.streaming_ui_path = "/practice"
    if not args.model:
        selected.model = profile_cfg.LANGUAGE_PRACTICE.llm_model
    if not args.transcription_engine and profile_cfg.LANGUAGE_PRACTICE.asr_engine is not None:
        selected.transcription_engine = profile_cfg.LANGUAGE_PRACTICE.asr_engine


def _apply_options(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
) -> bool:
    """Fold the flags into service settings and return whether the LLM runs externally."""
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    if args.practice_ui:
        _apply_practice_ui(args, selected)
    if args.model:
        selected.model = args.model
    if args.speech_engine:
        selected.speech_engine = profile_cfg.KoboldcppSpeechStartupEngine(args.speech_engine)
    if args.transcription_engine:
        selected.transcription_engine = profile_cfg.AsrStartupEngine(args.transcription_engine)
    if transcription.external(selected.transcription_engine) and (not selected.streaming_ui or args.image_on_demand):
        parser.error("External transcription requires the Lite proxy and the normal language-practice lifecycle")
    if speech.selected(selected) and args.image_on_demand:
        parser.error("An AudioCpp speech profile uses its own lifecycle; omit --image-on-demand")
    external = args.llm == "external"
    if external and not selected.streaming_ui:
        parser.error("External LLM needs the Lite proxy so the page can point at llama.cpp")
    if external and args.image_on_demand:
        parser.error("External LLM uses the normal lifecycle; omit --image-on-demand")
    return external


def _check_profile_ports(
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    audio_service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None,
    *,
    busy: Callable[[int], bool] | None = None,
) -> None:
    """Refuse an occupied port instead of starting a second session on the same profile."""
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    audio = speech_cfg.AUDIOCPP_SERVICE if audio_service is None else audio_service
    if not (speech.selected(selected) or transcription.external(selected.transcription_engine)):
        return
    ports = [speech_cfg.KOBOLDCPP_PORT]
    if selected.streaming_ui:
        ports.append(selected.streaming_ui_port)
    if speech.selected(selected) and selected.transcription_engine not in profile_cfg.AUDIOCPP_ASR_ENGINES:
        ports.append(audio.internal_port)
    is_busy = (lambda port: backend_running(port) or port_listening(port)) if busy is None else busy
    occupied = [port for port in ports if is_busy(port)]
    if occupied:
        raise RuntimeError(f"Kobold profile ports are occupied: {occupied}; close the existing session first")


def _start_lite_proxy(
    external: bool,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    *,
    launch_module_fn: Callable[..., Any] | None = None,
) -> subprocess.Popen[Any]:
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    proxy_args = ["--speech-engine", selected.speech_engine.value]
    if selected.transcription_engine is not None:
        proxy_args += ["--transcription-engine", selected.transcription_engine.value]
    if external:
        proxy_args += ["--external-endpoint", external_llm.base_url(), "--external-model", external_llm.ALIAS]
    start_module = launch_module if launch_module_fn is None else launch_module_fn
    return start_module(
        "scripts.launchers.koboldcpp.kobold_lite",
        "KoboldCpp Lite Proxy",
        mode=base_cfg.ConsoleTerminalLaunchMode.SPLIT_DEPENDENT,
        extra_args=proxy_args,
    )


def _start_stack(
    external: bool,
    usage_profile: str,
    *,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    audio_service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None,
    image_service: base_cfg.SdcppStartupRequestServiceSettings | None = None,
    log_dir: Path | None = None,
    generated_root: Path | None = None,
    launch_process_fn: Callable[..., Any] | None = None,
    launch_module_fn: Callable[..., Any] | None = None,
    start_kobold_fn: Callable[..., Any] | None = None,
) -> tuple[list[Running], Path]:
    selected = speech_cfg.KOBOLDCPP_SERVICE if service is None else service
    processes: list[Running] = []
    if transcription.external(selected.transcription_engine):
        asr_process = transcription.backend(selected.transcription_engine).start()
        if asr_process is not None:
            processes.append(("Transcription", asr_process))
    start = _start_kobold if start_kobold_fn is None else start_kobold_fn
    process, _, log_path = start(
        usage_profile,
        no_model=external,
        service=selected,
        log_dir=log_dir,
        generated_root=generated_root,
        launch_process_fn=launch_process_fn,
    )
    processes.append(("KoboldCpp Server", process))
    if external:
        directory = LOG_DIR if log_dir is None else log_dir
        directory.mkdir(parents=True, exist_ok=True)
        processes.insert(
            0, ("llama.cpp", external_llm.start(directory / f"llamacpp_external_{time.strftime('%Y%m%d-%H%M%S')}.log"))
        )
    if selected.streaming_ui and not backend_running(selected.streaming_ui_port):
        processes.append(("Streaming Lite", _start_lite_proxy(external, selected, launch_module_fn=launch_module_fn)))
    _start_proxy_services(
        processes,
        usage_profile,
        service=selected,
        audio_service=audio_service,
        image_service=image_service,
        launch_process_fn=launch_process_fn,
        launch_module_fn=launch_module_fn,
    )
    return processes, log_path


def _supervise(
    processes: list[tuple[str, subprocess.Popen[Any]]], *, sleep_fn: Callable[[float], None] | None = None
) -> None:
    """Block while the stack runs. A stopped dependency ends the session."""
    sleeper = time.sleep if sleep_fn is None else sleep_fn
    while processes:
        sleeper(2)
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


def _fold_image_flags(args: argparse.Namespace) -> None:
    """--no-image clears whatever the overlay default or another flag selected."""
    if args.no_image:
        args.with_image = args.image_on_demand = False


def main(
    argv: list[str] | None = None,
    *,
    service: speech_cfg.KoboldcppStartupServiceSettings | None = None,
    audio_service: speech_cfg.AudiocppStartupRequestServiceSettings | None = None,
    image_service: base_cfg.SdcppStartupRequestServiceSettings | None = None,
    start_kobold_fn: Callable[..., Any] | None = None,
    print_summary_fn: Callable[..., None] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    busy_fn: Callable[[int], bool] | None = None,
) -> None:
    selected, audio, image = _services(service, audio_service, image_service)
    parser = _build_parser()
    args = parser.parse_args(argv)
    _fold_image_flags(args)
    external = _apply_options(args, parser, selected)
    if args.image_on_demand:
        from scripts.launchers.runtime.image_on_demand import run

        open_ui = (
            (lambda process=None: _open_streaming_ui(process, service=selected)) if selected.streaming_ui else None
        )
        run(lambda: _start_kobold("standalone", service=selected)[0], open_ui)
        return
    if args.with_image:
        image.enabled = True
    _check_profile_ports(selected, audio, busy=busy_fn)
    try:
        processes, log_path = _start_stack(
            external,
            args.usage_profile,
            service=selected,
            audio_service=audio,
            image_service=image,
            start_kobold_fn=start_kobold_fn,
        )
        summary = _print_summary if print_summary_fn is None else print_summary_fn
        summary(log_path, args.usage_profile, service=selected, audio_service=audio, image_service=image)
        if selected.streaming_ui:
            Thread(target=_open_streaming_ui, kwargs={"service": selected}, daemon=True).start()
        _supervise(processes, sleep_fn=sleep_fn)
    except KeyboardInterrupt:
        print("\n[INFO] Stopping...")


if __name__ == "__main__":
    main()
