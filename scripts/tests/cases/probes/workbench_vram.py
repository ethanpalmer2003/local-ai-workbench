"""Measure workbench speech-combination VRAM through the hosted workbench pipeline.

The probe starts the real workbench HTTP handler in this process, selects each requested combination,
preloads its active stages through the workbench stage API and records adapter plus per-stage process
VRAM. When LLM and image are both active it sends one chat message, then generates an image from the
LLM reply using the default speaker description and LoRAs. Existing native sessions and occupied
service ports are refused, and every stage is unloaded before the hosted runtime is torn down.
"""

import argparse
import base64
import json
import os
import secrets
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, TypedDict

import requests

from scripts.benchmarks.shared.resources import resource_evidence
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import project_config as project_cfg
from scripts.config import speaker_profiles
from scripts.config.models import api as model_cfg
from scripts.config.models.packages import package_for_member
from scripts.launchers import launch_util
from scripts.launchers.runtime import gpu_memory
from scripts.launchers.runtime.resources import start_process_resources, stop_resource_watcher, summarize_resources
from scripts.launchers.shared.services import framework_identity, native
from scripts.launchers.shared.services.vram_estimate import _summary_peak_mb, record_vram_measurement
from scripts.launchers.shared.transport.multipart import audio_upload
from scripts.launchers.speech.asr import selector as asr_selector
from scripts.launchers.speech.asr.shared import stages as speech_stages
from scripts.launchers.workbench import actions, server
from scripts.shared.execution_context import require_native_execution
from scripts.tests.shared.native_suites import native_policy, refuse_existing_sessions, service_ports
from scripts.tests.shared.paths import CasePaths, RunPaths

TOKEN = secrets.token_urlsafe(24)
HEADERS = {"X-Workbench-Token": TOKEN}
DEFAULT_MESSAGE = "Describe a quiet scouting mission near an enemy facility with a teammate."


class _MemorySnapshot(TypedDict):
    used_mb: float | None
    process_used_mb: float | None
    other_ai_mb: float | None
    other_non_ai_mb: float | None
    total_mb: float | None
    available_mb: float | None


class _ProbeHandler(server.WorkbenchHandler):
    seams = server.ServerSeams(token=lambda: TOKEN)


def active_stages(lifecycle: dict[str, Any]) -> list[str]:
    """Stages whose mode is not unloaded, in the shared stage order."""
    states = lifecycle.get("stages") if isinstance(lifecycle, dict) else None
    if not isinstance(states, dict):
        return []
    return [
        stage
        for stage in speech_stages.STAGES
        if isinstance(states.get(stage), dict) and states[stage].get("mode") != "unloaded"
    ]


def image_request_payload(reply: str, description: str, loras: object) -> dict[str, Any]:
    """The full-stack test image payload for one assistant reply."""
    prompt = ", ".join(part for part in (description.strip(), reply.strip()) if part)
    payload: dict[str, Any] = {"prompt": prompt, "response_format": "b64_json"}
    if isinstance(loras, list) and loras:
        payload["loras"] = loras
    return payload


def memory_snapshot(snapshot: Any) -> _MemorySnapshot | None:
    """One GPU snapshot as a JSON-safe comparison row."""
    if snapshot is None:
        return None
    return {
        "used_mb": snapshot.used_mb,
        "process_used_mb": snapshot.process_used_mb,
        "other_ai_mb": snapshot.other_ai_mb,
        "other_non_ai_mb": snapshot.other_non_ai_mb,
        "total_mb": snapshot.total_mb,
        "available_mb": snapshot.available_mb,
    }


def _api(
    session: requests.Session,
    method: str,
    base: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 180,
) -> dict[str, Any]:
    url = base + path
    if method == "GET":
        response = session.get(url, headers=HEADERS, timeout=timeout)
    else:
        response = session.post(
            url, json=payload, headers={**HEADERS, "Content-Type": "application/json"}, timeout=timeout
        )
    if not response.ok:
        raise RuntimeError(f"{method} {path} answered {response.status_code}: {response.text[:300]}")
    return response.json()


def _await_workbench(session: requests.Session, base: str, deadline: float) -> dict[str, Any]:
    last = ""
    while time.monotonic() < deadline:
        try:
            response = session.get(base + "/api/speech-lifecycle", headers=HEADERS, timeout=3)
            if response.ok:
                payload = response.json()
                if isinstance(payload, dict) and "stages" in payload:
                    return payload
                last = str(payload)[:160]
            else:
                last = f"HTTP {response.status_code}"
        except Exception as error:
            last = str(error)
        time.sleep(0.2)
    raise TimeoutError(f"workbench practice runtime did not become ready: {last}")


def _set_stage(adapter: gpu_memory.GpuMemoryMonitor, monitors: list[gpu_memory.GpuMemoryMonitor], stage: str) -> None:
    adapter.stage = stage
    for monitor in monitors:
        monitor.stage = stage


def _process_snapshots(pids: dict[str, int | None]) -> dict[str, _MemorySnapshot | None]:
    return {
        stage: memory_snapshot(gpu_memory.get_gpu_memory_snapshot(pid)) if pid else None for stage, pid in pids.items()
    }


def _wait_stable(deadline_seconds: float = 90.0, minimum_seconds: float = 3.0) -> dict[str, Any]:
    started = time.monotonic()
    stable = 0
    last: float | None = None
    samples = 0
    while time.monotonic() - started < deadline_seconds:
        time.sleep(1.0)
        samples += 1
        snapshot = gpu_memory.get_adapter_snapshot()
        value = None if snapshot is None else snapshot.used_mb
        if value is not None and last is not None and abs(value - last) < 50:
            stable += 1
        else:
            stable = 0
        last = value
        if stable >= 4 and time.monotonic() - started >= minimum_seconds:
            return {"seconds": round(time.monotonic() - started, 2), "samples": samples, "stable": True}
    return {"seconds": round(time.monotonic() - started, 2), "samples": samples, "stable": False}


def _wait_image_loaded(pid: int, deadline_seconds: float = 120.0) -> dict[str, Any]:
    started = time.monotonic()
    while time.monotonic() - started < deadline_seconds:
        snapshot = gpu_memory.get_gpu_memory_snapshot(pid)
        used = None if snapshot is None else snapshot.process_used_mb
        if used is not None and used > 100:
            return {"seconds": round(time.monotonic() - started, 2), **_wait_stable(60.0, 3.0)}
        time.sleep(1.0)
    return {"seconds": round(time.monotonic() - started, 2), "stable": False}


def _start_monitor(pid: int, run: RunPaths, name: str, stage: str) -> gpu_memory.GpuMemoryMonitor:
    monitor = gpu_memory.GpuMemoryMonitor(pid, run.logs / f"{name}-process-vram.jsonl", fast_process=True)
    monitor.stage = stage
    monitor.__enter__()
    return monitor


def _start_run_resources(phase) -> tuple[threading.Event, list[dict[str, Any]], Any]:
    """Start full RAM, CPU and SSD sampling for one workbench stage run."""
    return start_process_resources(None, os.getpid(), phase)


def _finish_run_resources(
    run: RunPaths, name: str, stop: threading.Event, samples: list[dict[str, Any]], thread: Any
) -> dict[str, Any]:
    """Stop sampling, keep raw samples in logs and return the summarized resource report."""
    stop_resource_watcher(stop, thread)
    (run.logs / f"{name}-resources.json").write_text(json.dumps(samples, indent=2) + "\n", encoding="utf-8")
    return summarize_resources(samples)


def _start_adapter_and_resources(
    run: RunPaths, label: str
) -> tuple[gpu_memory.GpuMemoryMonitor, threading.Event, list[dict[str, Any]], Any]:
    """Start adapter VRAM and host resource sampling for one workbench measurement."""
    adapter = gpu_memory.GpuMemoryMonitor(None, run.logs / f"{label}-adapter-vram.jsonl", fast_adapter=True)
    adapter.stage = "baseline"
    adapter.__enter__()
    stop, samples, thread = _start_run_resources(lambda: adapter.stage)
    return adapter, stop, samples, thread


def _preload_stage(
    session: requests.Session,
    base: str,
    stage: str,
    run: RunPaths,
    name: str,
    monitors: list[gpu_memory.GpuMemoryMonitor],
    pids: dict[str, int | None],
    timeout: int = 240,
) -> float:
    """Preload one stage while monitoring any service process it launches."""
    started = time.perf_counter()

    def observe(process: subprocess.Popen[Any]) -> None:
        pid = process.pid
        if any(monitor.pid == pid for monitor in monitors):
            return
        monitors.append(_start_monitor(pid, run, name, f"{stage}_load"))
        pids[stage] = pid

    with native._observe_spawns(observe):
        _api(session, "POST", base, "/api/speech-stage", {"stage": stage, "mode": "preload"}, timeout=timeout)
    return round(time.perf_counter() - started, 2)


def _record_stage(
    runtime: dict[str, Any],
    session: requests.Session,
    base: str,
    stage: str,
    adapter: gpu_memory.GpuMemoryMonitor,
    monitors: list[gpu_memory.GpuMemoryMonitor],
    pids: dict[str, int | None],
) -> None:
    _set_stage(adapter, monitors, f"{stage}_load")
    load_seconds = _preload_stage(
        session, base, stage, runtime["run"], f"{runtime['combination']}-{stage}", monitors, pids
    )
    lifecycle = _api(session, "GET", base, "/api/speech-lifecycle")
    stage_info = lifecycle["stages"][stage]
    pid = stage_info.get("pid")
    if pid and not any(monitor.pid == int(pid) for monitor in monitors):
        stage_pid = int(pid)
        pids[stage] = stage_pid
        monitor = _start_monitor(stage_pid, runtime["run"], f"{runtime['combination']}-{stage}", f"{stage}_load")
        monitors.append(monitor)
    runtime["stage_loads"][stage] = {
        "api_seconds": load_seconds,
        "pid": pid,
        "state": stage_info.get("state"),
        "required_mb_after": stage_info.get("required_mb"),
        "requirement_source_after": stage_info.get("requirement_source"),
        "settle": _wait_image_loaded(int(pid)) if stage == "image" and pid else _wait_stable(),
    }


def _send_chat(
    session: requests.Session,
    base: str,
    message: str,
    adapter: gpu_memory.GpuMemoryMonitor,
    monitors: list[gpu_memory.GpuMemoryMonitor],
    pids: dict[str, int | None],
) -> dict[str, Any]:
    _set_stage(adapter, monitors, "llm_request")
    payload = {
        "messages": [{"role": "user", "content": message}],
        "max_tokens": 256,
        "temperature": 0.5,
        "stream": False,
        "reasoning_effort": "none",
        "chat_template_kwargs": {"enable_thinking": False},
    }
    started = time.perf_counter()
    response = _api(session, "POST", base, "/gateway/practice/v1/chat/completions", payload, timeout=180)
    reply = response["choices"][0]["message"]["content"].strip()
    if not reply:
        raise RuntimeError(f"LLM returned an empty reply: {response}")
    time.sleep(2.0)
    return {
        "seconds": round(time.perf_counter() - started, 2),
        "reply": reply,
        "reply_chars": len(reply),
        "adapter_after": memory_snapshot(gpu_memory.get_adapter_snapshot()),
        "processes_after": _process_snapshots(pids),
    }


def _send_image(
    session: requests.Session,
    base: str,
    reply: str,
    adapter: gpu_memory.GpuMemoryMonitor,
    monitors: list[gpu_memory.GpuMemoryMonitor],
    pids: dict[str, int | None],
) -> dict[str, Any]:
    profiles = speaker_profiles.profiles()
    default_id = speaker_profiles.default_speaker()
    speaker = next((row for row in profiles if row["id"] == default_id), {})
    description = str(speaker.get("description") or "")
    loras = speaker.get("loras") if isinstance(speaker, dict) else []
    payload = image_request_payload(reply, description, loras)
    _set_stage(adapter, monitors, "image_request")
    started = time.perf_counter()
    response = _api(session, "POST", base, "/gateway/practice/v1/images/generations", payload, timeout=240)
    data = response.get("data") or []
    if not data or not data[0].get("b64_json"):
        raise RuntimeError(f"Image response carried no b64_json: {str(response)[:240]}")
    image_bytes = base64.b64decode(data[0]["b64_json"])
    time.sleep(3.0)
    return {
        "seconds": round(time.perf_counter() - started, 2),
        "prompt_chars": len(payload["prompt"]),
        "speaker_description_chars": len(description),
        "speaker_lora_count": len(loras) if isinstance(loras, list) else 0,
        "image_bytes": len(image_bytes),
        "adapter_after": memory_snapshot(gpu_memory.get_adapter_snapshot()),
        "processes_after": _process_snapshots(pids),
    }


def _stage_model_id(stage: str, selected: dict[str, Any]) -> str | None:
    if stage in ("llm", "tts"):
        value = selected.get(stage)
        return (package_for_member(str(value)) or str(value)) if value else None
    if stage == "image":
        path = Path(base_cfg.SDCPP_MODELS[str(base_cfg.SDCPP_SERVICE.model)])
        label = model_cfg.label_for_path(path)
        if label:
            return package_for_member(label) or label
        return str(base_cfg.SDCPP_SERVICE.model)
    if stage == "asr":
        value = selected.get("asr")
        if not value:
            return None
        engine = profile_cfg.AsrStartupEngine(str(value))
        label = model_cfg.label_for_path(asr_selector.model(engine))
        return package_for_member(label) or label if label else None
    if stage == "videogen":
        video = model_cfg.first_by_filename_prefix("videogen", "unet/")
        if video is not None:
            return package_for_member(video.label) or video.label
    return None


def _framework_version(framework: str) -> str | None:
    version = framework_identity.framework_version(framework)
    if version or framework != "llamacpp":
        return version
    build_info = base_cfg.LLAMACPP_BUILDS.get(framework_identity.framework_build(framework))
    executable = build_info.bin_dir / project_cfg.exe_name("llama-server") if build_info else None
    if executable is None or not executable.is_file():
        return None
    try:
        result = subprocess.run([str(executable), "--version"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [line.strip() for line in (result.stdout + "\n" + result.stderr).splitlines() if line.strip()]
    if not lines:
        return None
    return lines[0].removeprefix("version: ").strip() or None


def _stage_framework(stage: str, selected: dict[str, Any]) -> str:
    if stage == "asr":
        value = str(selected.get("asr") or "")
        return "audiocpp" if value.startswith("audiocpp") else value.split("-", 1)[0]
    return {"llm": "llamacpp", "tts": "audiocpp", "asr": "audiocpp", "image": "sdcpp", "videogen": "comfyui"}.get(
        stage, "unknown"
    )


def _record_generation(
    result: dict[str, Any],
    monitors: list[gpu_memory.GpuMemoryMonitor],
    pids: dict[str, int | None],
    selected: dict[str, Any],
    run: RunPaths,
    resources: dict[str, Any] | None = None,
) -> None:
    if "llm_request" not in result or "image_request" not in result:
        return
    source = str(run.root / "artifacts" / "report.json")
    for stage, phase, framework in (("llm", "llm_request", "llamacpp"), ("image", "image_request", "sdcpp")):
        model_id = _stage_model_id(stage, selected)
        monitor = next((item for item in monitors if item.pid == pids.get(stage)), None)
        if model_id is None or monitor is None:
            continue
        summary = monitor.summary()
        request_peak = _summary_peak_mb(summary, phase)
        if request_peak is None:
            continue
        record_vram_measurement(
            model_id,
            framework,
            stage,
            summary,
            load_peak_mb=_summary_peak_mb(summary, f"{stage}_load"),
            request_peak_mb=request_peak,
            source=source,
            source_kind="workbench_vram_combination",
            resources=resources,
            framework_version=_framework_version(framework) or "",
        )


def _wait_comfyui(deadline_seconds: float = 180.0) -> dict[str, Any]:
    started = time.monotonic()
    deadline = started + deadline_seconds
    while time.monotonic() < deadline:
        try:
            response = requests.get(f"http://127.0.0.1:{base_cfg.COMFYUI_PORT}/system_stats", timeout=2)
            if response.ok:
                return {"ready": True, "seconds": round(time.monotonic() - started, 2)}
        except requests.RequestException:
            pass
        time.sleep(0.5)
    return {"ready": False, "seconds": round(time.monotonic() - started, 2)}


def _send_tts(
    session: requests.Session,
    base: str,
    adapter: gpu_memory.GpuMemoryMonitor,
    monitors: list[gpu_memory.GpuMemoryMonitor],
    pids: dict[str, int | None],
) -> tuple[dict[str, Any], bytes]:
    _set_stage(adapter, monitors, "tts_request")
    payload = {"input": "Hello there, this is a short voice test.", "response_format": "wav", "stream": False}
    started = time.perf_counter()
    response = session.post(
        base + "/gateway/practice/v1/audio/speech",
        json=payload,
        headers={**HEADERS, "Content-Type": "application/json"},
        timeout=180,
    )
    if not response.ok:
        raise RuntimeError(f"TTS request answered {response.status_code}: {response.text[:300]}")
    audio = response.content
    if not audio.startswith(b"RIFF"):
        raise RuntimeError("TTS request returned no WAV audio")
    time.sleep(2.0)
    return (
        {
            "seconds": round(time.perf_counter() - started, 2),
            "wav_bytes": len(audio),
            "adapter_after": memory_snapshot(gpu_memory.get_adapter_snapshot()),
            "processes_after": _process_snapshots(pids),
        },
        audio,
    )


def _send_asr(
    session: requests.Session,
    base: str,
    audio: bytes,
    adapter: gpu_memory.GpuMemoryMonitor,
    monitors: list[gpu_memory.GpuMemoryMonitor],
    pids: dict[str, int | None],
) -> dict[str, Any]:
    if not audio:
        raise RuntimeError("No TTS WAV available for the ASR request")
    body, content_type = audio_upload(audio, {"language": "en", "response_format": "json"})
    _set_stage(adapter, monitors, "asr_request")
    started = time.perf_counter()
    response = session.post(
        base + "/gateway/practice/v1/audio/transcriptions",
        data=body,
        headers={**HEADERS, "Content-Type": content_type},
        timeout=180,
    )
    if not response.ok:
        raise RuntimeError(f"ASR request answered {response.status_code}: {response.text[:300]}")
    time.sleep(2.0)
    return {
        "seconds": round(time.perf_counter() - started, 2),
        "response_bytes": len(response.content),
        "adapter_after": memory_snapshot(gpu_memory.get_adapter_snapshot()),
        "processes_after": _process_snapshots(pids),
    }


def _send_video(
    session: requests.Session,
    base: str,
    prompt: str,
    adapter: gpu_memory.GpuMemoryMonitor,
    monitors: list[gpu_memory.GpuMemoryMonitor],
    pids: dict[str, int | None],
) -> dict[str, Any]:
    _set_stage(adapter, monitors, "video_request")
    payload = {"backend": "comfyui-video", "prompt": prompt}
    started = time.perf_counter()
    response = _api(session, "POST", base, "/gateway/practice/workspace/generate", payload, timeout=900)
    result = response.get("videogen") or response.get("image") or {}
    if not isinstance(result, dict) or not result.get("b64"):
        raise RuntimeError(f"ComfyUI video response carried no video: {str(response)[:300]}")
    video_bytes = base64.b64decode(result["b64"])
    time.sleep(3.0)
    return {
        "seconds": round(time.perf_counter() - started, 2),
        "video_bytes": len(video_bytes),
        "adapter_after": memory_snapshot(gpu_memory.get_adapter_snapshot()),
        "processes_after": _process_snapshots(pids),
    }


def _unload_stages(session: requests.Session, base: str) -> dict[str, Any]:
    lifecycle = _api(session, "GET", base, "/api/speech-lifecycle")
    errors: list[str] = []
    for stage in reversed(active_stages(lifecycle)):
        try:
            _api(session, "POST", base, "/api/speech-stage", {"stage": stage, "mode": "unloaded"}, timeout=30)
        except Exception as error:
            errors.append(f"{stage}: {error}")
    time.sleep(1.0)
    return {"errors": errors, "adapter_after": memory_snapshot(gpu_memory.get_adapter_snapshot())}


def _measure_combination(
    combination: str, args: argparse.Namespace, session: requests.Session, base: str, run: RunPaths
) -> dict[str, Any]:
    _await_workbench(session, base, time.monotonic() + 30)
    adapter, resource_stop, resource_samples, resource_thread = _start_adapter_and_resources(run, combination)
    monitors: list[gpu_memory.GpuMemoryMonitor] = []
    pids: dict[str, int | None] = {}
    result: dict[str, Any] = {
        "combination": combination,
        "baseline_adapter": memory_snapshot(gpu_memory.get_adapter_snapshot()),
        "run": run,
        "stage_loads": {},
        "process_summaries": {},
        "workload": args.workload,
    }
    try:
        time.sleep(2.0)
        applied = _api(session, "POST", base, "/api/speech-load-combination", {"combination": combination})
        active = active_stages(applied)
        result["selected"] = _api(session, "GET", base, "/api/speech-models").get("selected")
        result["active_stages"] = active
        result["modes"] = {stage: applied["stages"][stage].get("mode") for stage in active}
        result["static_requirements"] = {
            stage: {
                "required_mb": applied["stages"][stage].get("required_mb"),
                "requirement_source": applied["stages"][stage].get("requirement_source"),
            }
            for stage in active
        }
        for stage in active:
            _record_stage(result, session, base, stage, adapter, monitors, pids)
        _set_stage(adapter, monitors, "all_loaded")
        time.sleep(2.0)
        all_stages = _api(session, "GET", base, "/api/speech-lifecycle")["stages"]
        result["all_loaded"] = {
            "adapter": memory_snapshot(gpu_memory.get_adapter_snapshot()),
            "processes": _process_snapshots(pids),
            "stages": all_stages,
            "requirements": {
                stage: {
                    "required_mb": all_stages[stage].get("required_mb"),
                    "requirement_source": all_stages[stage].get("requirement_source"),
                }
                for stage in active
            },
        }
        if result["all_loaded"]["adapter"] and result["baseline_adapter"]:
            result["all_loaded"]["adapter_delta_from_baseline_mb"] = round(
                result["all_loaded"]["adapter"]["used_mb"] - result["baseline_adapter"]["used_mb"], 1
            )
        if args.workload == "auto" and "llm" in active and "image" in active:
            chat = _send_chat(session, base, args.message, adapter, monitors, pids)
            result["llm_request"] = chat
            result["image_request"] = _send_image(session, base, chat["reply"], adapter, monitors, pids)
            result["stages_after_requests"] = _api(session, "GET", base, "/api/speech-lifecycle")["stages"]
            _record_generation(
                result, monitors, pids, result["selected"] or {}, run, summarize_resources(list(resource_samples))
            )
        elif args.workload == "auto":
            result["workload_note"] = "Only load measurement ran for this combination"
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        result["unload"] = _unload_stages(session, base)
        for monitor in monitors:
            monitor.__exit__()
        adapter.__exit__()
        result["adapter_summary"] = adapter.summary()
        for stage, pid in pids.items():
            monitor = next((item for item in monitors if item.pid == pid), None)
            if monitor is not None:
                result["process_summaries"][stage] = monitor.summary()
        result["resources"] = _finish_run_resources(run, combination, resource_stop, resource_samples, resource_thread)
        for key in ("baseline_adapter", "run"):
            result[key] = result[key] if key != "run" else str(result[key].root)
    return result


def _default_workload(
    stage: str,
    args: argparse.Namespace,
    session: requests.Session,
    base: str,
    adapter: gpu_memory.GpuMemoryMonitor,
    monitors: list[gpu_memory.GpuMemoryMonitor],
    pids: dict[str, int | None],
    audio: bytes,
) -> tuple[dict[str, Any], bytes]:
    if stage == "tts":
        return _send_tts(session, base, adapter, monitors, pids)
    if stage == "asr":
        return _send_asr(session, base, audio, adapter, monitors, pids), audio
    if stage == "llm":
        return _send_chat(session, base, args.message, adapter, monitors, pids), audio
    if stage == "image":
        return _send_image(session, base, args.message, adapter, monitors, pids), audio
    return _send_video(session, base, args.message, adapter, monitors, pids), audio


def _record_default_generation(
    result: dict[str, Any],
    monitor: gpu_memory.GpuMemoryMonitor | None,
    run: RunPaths,
    resources: dict[str, Any] | None = None,
) -> None:
    if monitor is None or not result["model_id"]:
        return
    stage = result["stage"]
    summary = monitor.summary()
    request_peak = _summary_peak_mb(summary, f"{stage}_request")
    if request_peak is None:
        return
    load_peak = _summary_peak_mb(summary, f"{stage}_load")
    record_vram_measurement(
        str(result["model_id"]),
        str(result["framework"]),
        stage,
        summary,
        load_peak_mb=load_peak,
        request_peak_mb=request_peak,
        source=str(run.root / "artifacts" / "report.json"),
        source_kind="workbench_vram_default",
        resources=resources,
        framework_version=_framework_version(str(result["framework"])) or "",
    )
    result["generation"] = {
        "process_peak_mb": summary.get("peak_process_used_mb"),
        "load_peak_mb": load_peak,
        "request_peak_mb": request_peak,
        "samples": summary.get("samples"),
    }


def _measure_default_stage(
    stage: str,
    args: argparse.Namespace,
    session: requests.Session,
    base: str,
    run: RunPaths,
    selected: dict[str, Any],
    audio: bytes,
) -> tuple[dict[str, Any], bytes]:
    adapter, resource_stop, resource_samples, resource_thread = _start_adapter_and_resources(run, f"default-{stage}")
    monitors: list[gpu_memory.GpuMemoryMonitor] = []
    pids: dict[str, int | None] = {}
    result: dict[str, Any] = {
        "stage": stage,
        "model_id": _stage_model_id(stage, selected),
        "framework": _stage_framework(stage, selected),
        "baseline_adapter": memory_snapshot(gpu_memory.get_adapter_snapshot()),
    }
    try:
        time.sleep(1.5)
        _set_stage(adapter, monitors, f"{stage}_load")
        load_seconds = _preload_stage(session, base, stage, run, f"default-{stage}", monitors, pids, timeout=300)
        lifecycle = _api(session, "GET", base, "/api/speech-lifecycle")
        stage_info = lifecycle["stages"][stage]
        pid = stage_info.get("pid")
        if pid:
            stage_pid = int(pid)
            pids[stage] = stage_pid
            if not any(monitor.pid == stage_pid for monitor in monitors):
                monitors.append(_start_monitor(stage_pid, run, f"default-{stage}", f"{stage}_load"))
        if stage == "image" and pid:
            settle = _wait_image_loaded(int(pid))
        elif stage == "videogen":
            settle = _wait_comfyui()
        else:
            settle = _wait_stable()
        result["load"] = {
            "api_seconds": load_seconds,
            "pid": pid,
            "state": stage_info.get("state"),
            "required_mb": stage_info.get("required_mb"),
            "requirement_source": stage_info.get("requirement_source"),
            "settle": settle,
        }
        request, audio = _default_workload(stage, args, session, base, adapter, monitors, pids, audio)
        result[f"{stage}_request"] = request
        monitor = next((item for item in monitors if item.pid == pids.get(stage)), monitors[0] if monitors else None)
        _record_default_generation(result, monitor, run, summarize_resources(list(resource_samples)))
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        result["unload"] = _unload_stages(session, base)
        for monitor in monitors:
            monitor.__exit__()
        adapter.__exit__()
        result["adapter_summary"] = adapter.summary()
        for pid in pids.values():
            monitor = next((item for item in monitors if item.pid == pid), None)
            if monitor is not None:
                result["process_summary"] = monitor.summary()
        result["resources"] = _finish_run_resources(
            run, f"default-{stage}", resource_stop, resource_samples, resource_thread
        )
    return result, audio


def _measure_defaults(
    args: argparse.Namespace, session: requests.Session, base: str, run: RunPaths
) -> list[dict[str, Any]]:
    _api(session, "POST", base, "/api/speech-default", {})
    selected = _api(session, "GET", base, "/api/speech-models").get("selected") or {}
    rows: list[dict[str, Any]] = []
    audio = b""
    for stage in ("tts", "asr", "llm", "image"):
        row, audio = _measure_default_stage(stage, args, session, base, run, selected, audio)
        rows.append(row)
        print(f"[OK] default {stage} measured", flush=True)
    return rows


def _serve_workbench(run: RunPaths) -> tuple[server.ExclusiveThreadingHTTPServer, threading.Thread, str]:
    actions.autostart_practice()
    httpd = server.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), _ProbeHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread, f"http://127.0.0.1:{httpd.server_port}"


def _restore_selection(original: bytes | None) -> None:
    if original is None:
        return
    state = project_cfg.component("speech/asr/shared").state_dir / "practice_models.json"
    if state.is_file() and state.read_bytes() != original:
        state.write_bytes(original)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--combinations",
        nargs="+",
        choices=speech_stages.COMBINATIONS,
        default=["llm_image"],
        help="Workbench combinations to measure in order",
    )
    parser.add_argument("--workload", choices=("auto", "none"), default="auto", help="auto runs chat then image")
    parser.add_argument("--message", default=DEFAULT_MESSAGE, help="Chat message used for the LLM request")
    parser.add_argument(
        "--defaults", action="store_true", help="Measure generation peaks for plain workbench defaults, excluding video"
    )
    args = parser.parse_args()
    context = dict(require_native_execution("Workbench VRAM measurement"))
    run = CasePaths(__file__).new_run()
    state = project_cfg.component("speech/asr/shared").state_dir / "practice_models.json"
    original_state = state.read_bytes() if state.is_file() else None
    report: dict[str, Any] = {
        "name": "workbench_vram",
        "category": "probes",
        "status": "running",
        "reasoning": "Workbench hosted pipeline; sampled GPU counters",
        "execution_context": context,
        "combinations": [],
        "defaults": [],
        "evidence_root": str(run.root),
    }
    started = time.perf_counter()
    httpd = thread = None
    base = ""
    session = requests.Session()
    success = False
    try:
        with native_policy():
            refuse_existing_sessions()
            httpd, thread, base = _serve_workbench(run)
            _await_workbench(session, base, time.monotonic() + 60)
            if args.defaults:
                report["defaults"] = _measure_defaults(args, session, base, run)
            else:
                for combination in args.combinations:
                    row = _measure_combination(combination, args, session, base, run)
                    report["combinations"].append(row)
                    print(f"[OK] {combination} measured", flush=True)
            remaining = [port for port in service_ports() if launch_util.port_listening(port)]
            report["cleanup_ports_clear"] = not remaining
            report["remaining_ports"] = remaining
            success = not remaining
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
        print(f"[FAIL] {report['error']}", flush=True)
    finally:
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        if thread is not None:
            thread.join(timeout=5)
        actions._teardown_practice()
        _restore_selection(original_state)
        report["status"] = "completed" if success else "failed"
        report["total_seconds"] = round(time.perf_counter() - started, 2)
        report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        vram = {
            "combinations": {
                str(row.get("combination")): {
                    "adapter": row.get("adapter_summary"),
                    "processes": row.get("process_summaries"),
                }
                for row in report["combinations"]
            },
            "defaults": {
                str(row.get("stage")): {"adapter": row.get("adapter_summary"), "process": row.get("process_summary")}
                for row in report["defaults"]
            },
        }
        host = {
            "combinations": {str(row.get("combination")): row.get("resources") for row in report["combinations"]},
            "defaults": {str(row.get("stage")): row.get("resources") for row in report["defaults"]},
        }
        evidence = resource_evidence(vram=vram, host=host, context=report["execution_context"])
        (run.artifacts / "resources.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        run.write_report(report)
        print(f"[OUTPUT] {run.root}", flush=True)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
