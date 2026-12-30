"""llama.cpp server launcher.

- base INI settings plus profile overrides.

what --dry-run prints for --log-file. A real launch picks a timestamped path
  under the same tree. Never a temporary directory: these launchers also run
  from the harness terminal, whose sandbox only permits writes in the project
"""

import argparse
import configparser
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.llamacpp import profiles as llama_profiles
from scripts.config.models import api as model_cfg
from scripts.config.shared import memory_units
from scripts.launchers.launch_util import (
    build_cli_args,
    kill_process_tree,
    launch_process,
    print_ready,
    report_exit,
    run_console_launcher,
    trigger_preload,
    wait_for_backend,
)
from scripts.launchers.runtime import gpu_selection
from scripts.launchers.runtime.gpu_memory import get_gpu_memory_snapshot
from scripts.launchers.shared.services.vram_estimate import MIB, inspect_model_layout, plan_model_memory
from scripts.shared.tables import render_table

DRY_RUN_LOG_FILE = project_cfg.component("llamacpp").logs_dir / "llama_server.log"
DENSE_SHARED_SPILL_MB = 1800.0


def _mib_text(value: float, decimals: int = 1) -> str:
    """A MiB count in the one configured memory unit."""
    return memory_units.format_memory(value * 1024**2, decimals=decimals)


def _merge_profile(profile: llama_profiles.LLMProfile, overrides: dict[str, str] | None) -> llama_profiles.LLMProfile:
    """Apply supported CLI profile overrides.

    - without weakening the profile type.
    """
    for key in overrides or {}:
        if key not in {"model", "ini"}:
            raise ValueError(f"Unsupported profile override: {key}")
    return replace(profile, **(overrides or {}))


def _model_path(name: str) -> Path:
    """Resolve a profile's catalog label, or a path from a CLI override.

    A label carries its owner group and a slash, so it goes through the catalog and follows a model
    moved to another group. A bare filename keeps the old coding_models default, and an absolute path
    is used as given.
    """
    path = Path(name)
    if path.is_absolute():
        return path
    if "/" in name:
        return model_cfg.path(name)
    return project_cfg.LLMS_CODING_MODELS_DIR / path


class LlamaConfig:
    def __init__(
        self,
        profile_name: str | None = None,
        build_name: str | None = None,
        build_dir: str | Path | None = None,
        prof_overrides: dict[str, str] | None = None,
        ini_overrides: dict[str, str] | None = None,
        skip_ini: bool = False,
        profiles: dict[str, llama_profiles.LLMProfile] | None = None,
        port: int | None = None,
        context_size: int | None = None,
    ) -> None:
        """a run's context choice wins over the profile's own default and is recorded by the caller.

        the profile names a catalog label. A CLI override may
        still pass a basename or a raw path
        """
        build = self._resolve_build(build_name, build_dir)
        self.name: str = profile_name or build.default_profile or base_cfg.LLAMACPP_ACTIVE_CODING_AGENT_PROFILE
        profiles = profiles if profiles is not None else llama_profiles.LLAMACPP_PROFILES

        if self.name not in profiles:
            raise ValueError(f"Unknown profile: {self.name}")

        self.profile = _merge_profile(profiles[self.name], prof_overrides)
        if context_size is not None:
            self.profile = replace(self.profile, extra_args={**self.profile.extra_args, "ctx-size": str(context_size)})
        self.build_dir: Path
        self.build_extra: dict[str, str]
        self.build_dir, self.build_extra = Path(build.bin_dir), dict(build.extra_args)
        self.build_env = dict(build.env)
        self.unsupported_server_args = build.unsupported_server_args
        self.model: Path = _model_path(self.profile.model)
        if self.dense_model:
            self.build_env.setdefault("GGML_VK_DISABLE_HOST_VISIBLE_VIDMEM", "1")
        self.exe: Path = self.build_dir / project_cfg.exe_name("llama-server")
        self.ini_path: Path = base_cfg.LLAMACPP_INI_DIR / self.profile.ini
        self.skip_ini: bool = skip_ini
        self.ini_overrides: dict[str, str] = ini_overrides or {}
        self.port: int = base_cfg.LLAMACPP_SERVICE.port if port is None else port

    def _resolve_build(self, name: str | None, dir_path: str | Path | None) -> base_cfg.LlamacppStartupBuild:
        builds = base_cfg.LLAMACPP_BUILDS

        if name:
            if name not in builds:
                raise ValueError(f"Unknown build: {name}")
            return builds[name]

        if dir_path:
            dp = Path(dir_path).resolve()
            for build in builds.values():
                if Path(build.bin_dir).resolve() == dp:
                    return build
            return base_cfg.LlamacppStartupBuild(bin_dir=dp)

        return builds[base_cfg.llamacpp_build("coding")]

    @property
    def alias(self) -> str:
        """The model id llama-server reports and every client must request."""
        return self.model.stem

    def get_ini(self) -> dict[str, str]:
        """the shared INI holds every flag each model would otherwise repeat. A profile INI carries only its.

        own overrides, and llama.cpp's own
        defaults cover the rest.
        """
        if self.skip_ini:
            return {}

        parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
        parser.read([str(base_cfg.LLAMACPP_INI_DIR / "defaults.ini"), str(self.ini_path)])
        return {**dict(parser.defaults()), **self.ini_overrides}

    def build_cmd(self, log_file: Path) -> list[str]:
        """profiles override shared INI defaults, including MTP and context settings. A key the.

        caller set with --ini-set stays the single source,
        so the command never carries both.
        """
        args = ["-m", str(self.model), "--alias", self.alias]
        if self.profile.ple:
            args += ["--ple", str(_model_path(self.profile.ple))]
        args += build_cli_args(
            {
                **{
                    key: value
                    for key, value in base_cfg.LLAMACPP_SERVER_ARGS.items()
                    if key.lstrip("-") not in self.unsupported_server_args
                },
                "--host": base_cfg.LLAMACPP_SERVICE.listen_ip,
                "--port": self.port,
                "-lv": base_cfg.LLAMACPP_SERVICE.verbosity,
            }
        )

        if self.build_extra:
            args += build_cli_args(self.build_extra)

        args += ["--log-file", str(log_file)]

        for key, value in self.get_ini().items():
            if key == "model":
                continue
            if key == "jinja":
                if value.lower() in ("on", "true", "1"):
                    args.append("--jinja")
                continue
            args += build_cli_args({key: value})

        profile_extra = {key: value for key, value in self.profile.extra_args.items() if key not in self.ini_overrides}
        if profile_extra:
            args += build_cli_args(profile_extra)
        args += list(self.profile.flags)
        return [str(self.exe)] + args

    @property
    def dense_model(self) -> bool:
        """Whether the profile is a dense model whose weights must stay in VRAM."""
        if self.profile.ple or any(
            key in self.profile.extra_args for key in ("n-cpu-moe", "cpu-moe", "moe-cache-mib", "moe-cache-fit")
        ):
            return False
        return not inspect_model_layout(self.model).is_moe

    @property
    def dense_guard_applies(self) -> bool:
        """Whether this is a dense no-offload profile that must stay in dedicated VRAM."""
        if not self.dense_model or "n-cpu-ffn" in self.profile.extra_args:
            return False
        return str(self.profile.extra_args.get("fit", "")).lower() == "off"

    def dense_fit_refusal(self, snapshot: Any | None = None) -> str:
        """Refuse a dense no-offload profile when free VRAM cannot hold its weights and KV.

        Applies to profiles that set `fit` off and carry no expert or FFN offload flags. The estimate
        uses the shared memory planner. a host GPU query that is unavailable skips the guard.
        """
        if not self.dense_guard_applies:
            return ""
        layout = inspect_model_layout(self.model)
        context = int(self.profile.extra_args.get("ctx-size") or self.get_ini().get("ctx-size") or 0)
        plan = plan_model_memory(layout, context=context)
        current = get_gpu_memory_snapshot() if snapshot is None else snapshot
        if current is None or current.total_mb is None or current.used_mb is None:
            return ""
        free_mib = current.total_mb - current.used_mb
        needed_mib = plan.max_vram_bytes / MIB
        if needed_mib <= free_mib:
            return ""
        needed = _mib_text(needed_mib, decimals=0)
        free = _mib_text(free_mib, decimals=0)
        total = _mib_text(current.total_mb, decimals=0)
        return (
            f"[FAIL] dense profile {self.name} needs {needed} VRAM at {context} context; "
            f"{free} of {total} free. Refusing to spill; free VRAM or use a minimum-offload profile"
        )

    def dense_spill_refusal(self, before: Any | None, after: Any | None) -> str:
        """Refuse a dense no-offload profile that put weights in shared GPU memory (system RAM)."""
        if not self.dense_model or before is None or after is None:
            return ""
        before_shared = getattr(before, "shared_used_mb", None)
        after_shared = getattr(after, "shared_used_mb", None)
        if before_shared is None or after_shared is None:
            return ""
        spilled_mib = after_shared - before_shared
        if spilled_mib <= DENSE_SHARED_SPILL_MB:
            return ""
        spilled = _mib_text(spilled_mib, decimals=0)
        return (
            f"[FAIL] dense profile {self.name} spilled {spilled} into shared GPU memory "
            "(system RAM) after load; dense weights must stay in VRAM. Free VRAM or use a "
            "minimum-offload profile"
        )


def _parse_kv_list(pairs: list[str]) -> dict[str, str]:
    """--ini-set/--ini-profile-set entries as a dict."""
    out = {}
    for pair in pairs:
        if "=" not in pair:
            raise SystemExit(f"expected KEY=VALUE, got: {pair!r}")
        key, _, value = pair.partition("=")
        out[key.strip()] = value.strip()
    return out


def add_config_args(parser: argparse.ArgumentParser) -> None:
    """The server-config CLI every llama.cpp client launcher accepts."""
    parser.add_argument("--llama-cpp-dir", default=None, help="Raw override for the llama.cpp build dir.")
    parser.add_argument("--llama-cpp-build", default=None, help="Select a named build from base_cfg.LLAMACPP_BUILDS.")
    parser.add_argument("--ini-profile", default=None, help="Override base_cfg.LLAMACPP_ACTIVE_CODING_AGENT_PROFILE.")
    parser.add_argument("--ini-skip", action="store_true", help="Skip parsing the profile's base INI entirely.")
    parser.add_argument("--ini-set", action="append", default=[], metavar="KEY=VALUE", help="Override any INI key.")
    parser.add_argument(
        "--ini-profile-set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Override profile identity fields (e.g. ini=other.ini, model=catalog/label).",
    )


def config_from_args(args: argparse.Namespace, port: int | None = None) -> LlamaConfig:
    """The server configuration an add_config_args CLI describes.

    a named build that is not on disk is the only selection this refuses. Everything else fails where
      llama-server rejects it, so a parked build stays selectable until its directory is gone
    """
    named = base_cfg.LLAMACPP_BUILDS.get(args.llama_cpp_build) if args.llama_cpp_build else None
    if named is not None and not Path(named.bin_dir).is_dir():
        raise SystemExit(
            f"{args.llama_cpp_build} is not installed: {named.bin_dir} does not exist; "
            f"see {project_cfg.repo_relative(project_cfg.LLAMACPP_BUILDS_DOC)}"
        )
    return LlamaConfig(
        profile_name=args.ini_profile,
        build_name=args.llama_cpp_build,
        build_dir=args.llama_cpp_dir,
        prof_overrides=_parse_kv_list(args.ini_profile_set),
        ini_overrides=_parse_kv_list(args.ini_set),
        skip_ini=args.ini_skip,
        port=port,
    )


def config_argv(args: argparse.Namespace) -> list[str]:
    """The add_config_args flags to hand on to another launcher."""
    argv: list[str] = []

    for flag, value in (
        ("--llama-cpp-dir", args.llama_cpp_dir),
        ("--llama-cpp-build", args.llama_cpp_build),
        ("--ini-profile", args.ini_profile),
    ):
        if value:
            argv += [flag, value]

    if args.ini_skip:
        argv.append("--ini-skip")

    for value in args.ini_set:
        argv += ["--ini-set", value]

    for value in args.ini_profile_set:
        argv += ["--ini-profile-set", value]

    return argv


def config_given(args: argparse.Namespace) -> bool:
    """True when the caller configured a server an already-running one cannot honor."""
    return bool(config_argv(args))


@dataclass
class LlamaAllocationReport:
    projected_mb: float | None = None
    available_before_mb: float | None = None
    offloaded_layers: int | None = None
    total_layers: int | None = None
    buffer_lines: list[str] = field(default_factory=list)


class LlamaMonitor:
    def __init__(self, log_file: Path, *, waiter: Callable[..., bool] | None = None) -> None:
        self.log_file: Path = log_file
        self._waiter = wait_for_backend if waiter is None else waiter

    def wait_ready(self, port: int, process: subprocess.Popen[Any] | None) -> bool:
        """readiness comes from /health, never from the log: "all slots are.

          idle" is trace level, so any lowered --verbosity would hide it and
          this would report a timeout against a server that was serving
        the process we started ends the wait the moment it exits.
        """
        print("[llm] waiting for llama-server...")

        return self._waiter(port, base_cfg.LLAMACPP_SERVICE.ready_timeout_s, process=process)

    def allocation_report(self) -> LlamaAllocationReport:
        report = LlamaAllocationReport()
        if not self.log_file.is_file():
            return report
        for line in self.log_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if m := re.search(r"projected to use\s+([\d.]+).*vs\.\s+([\d.]+)", line):
                report.projected_mb, report.available_before_mb = float(m.group(1)), float(m.group(2))
            if m := re.search(r"offloaded (\d+)/(\d+) layers to GPU", line):
                report.offloaded_layers, report.total_layers = int(m.group(1)), int(m.group(2))
            if m := re.search(r"(\S+\s+(?:model|KV|compute) buffer size\s*=\s*[\d.]+\s*MiB)", line):
                buffer = m.group(1)
                if buffer not in report.buffer_lines:
                    report.buffer_lines.append(buffer)
        return report

    def print_summary(self) -> None:
        report = self.allocation_report()
        if report.projected_mb is None and not report.buffer_lines and report.offloaded_layers is None:
            print("[llm] native allocation details unavailable; use --log-verbosity 4")
            return
        print("[llm] native allocation report:")
        if report.offloaded_layers is not None:
            print(f"  [INFO] > GPU layers: {report.offloaded_layers}/{report.total_layers}")
        if report.projected_mb is not None and report.available_before_mb is not None:
            projected = _mib_text(report.projected_mb)
            available = _mib_text(report.available_before_mb)
            remaining = _mib_text(report.available_before_mb - report.projected_mb)
            print(f"  [INFO] > Estimated VRAM use: {projected}")
            print(f"  [INFO] > Available before load: {available}")
            print(f"  [INFO] > Estimated remaining: {remaining}")
        if report.buffer_lines:
            print(render_table([[line] for line in report.buffer_lines], ("native buffer",)))


def _warmup(conf: LlamaConfig, *, preload: Callable[..., None] | None = None) -> None:
    """finish before short-lived launchers exit and discard a daemon thread."""
    if base_cfg.LLAMACPP_SERVICE.warmup:
        print("[llm] warming up with a one-token request...")
    trigger = trigger_preload if preload is None else preload
    trigger(
        enabled=base_cfg.LLAMACPP_SERVICE.warmup,
        tag="llm",
        url=f"{base_cfg.llama_base_url(conf.port)}/chat/completions",
        payload={
            "model": conf.alias,
            "messages": [{"role": "user", "content": "Hello"}],
            "max_tokens": 1,
            "stream": False,
        },
        on_success=lambda: print("[llm] warmup complete"),
        background=False,
    )


def launch(
    extra_args: list[str] | None = None,
    conf: LlamaConfig | None = None,
    mode: base_cfg.ConsoleTerminalLaunchMode | None = None,
    log_dir: Path | None = None,
    clear_port: bool = True,
    *,
    launch_process_fn: Callable[..., subprocess.Popen[Any]] | None = None,
    monitor_factory: Callable[[Path], Any] | None = None,
    kill_tree: Callable[..., None] | None = None,
    gpu_device_id: Callable[[Path], str] | None = None,
    preload_fn: Callable[..., None] | None = None,
):
    """a Vulkan build would otherwise see the integrated adapter too. Naming the discrete one is the.

    blocker that keeps an accidental iGPU run from passing as a GPU benchmark. Resolved here, not in
    build_cmd, so describing a command stays side-effect free.
    """
    conf = conf or LlamaConfig()
    baseline = get_gpu_memory_snapshot() if conf.dense_guard_applies else None
    refusal = conf.dense_fit_refusal(baseline)
    if refusal:
        raise SystemExit(refusal)
    launch_fn = launch_process if launch_process_fn is None else launch_process_fn
    make_monitor = LlamaMonitor if monitor_factory is None else monitor_factory
    kill = kill_process_tree if kill_tree is None else kill_tree
    device_id = gpu_selection.discrete_device_id if gpu_device_id is None else gpu_device_id
    preload = trigger_preload if preload_fn is None else preload_fn
    monitor_log = (log_dir or project_cfg.component("llamacpp").logs_dir) / f"llama_server_{time.time_ns()}.log"
    monitor_log.parent.mkdir(parents=True, exist_ok=True)
    monitor = make_monitor(monitor_log)

    print(f"[llm] profile: {conf.name} | model: {conf.model.name}")
    build_args = f" (args: {conf.build_extra})" if conf.build_extra else ""
    print(f"[llm] build:   {conf.build_dir}{build_args}")

    ini_display = "skipped (--ini-skip)" if conf.skip_ini else f"{conf.ini_path.name} [DEFAULT]"
    print(f"[llm] ini:     {ini_display}")

    profile_extra = conf.profile.extra_args
    if profile_extra:
        print(f"[llm] profile args: {profile_extra}")

    cmd = [*conf.build_cmd(monitor.log_file), *(extra_args or [])]
    if (conf.build_dir / "ggml-vulkan.dll").is_file():
        cmd += build_cli_args({"--device": device_id(conf.exe)})
    port = conf.port
    startup_marker = monitor.log_file.with_suffix(".ready")
    terminal_cmd = [
        sys.executable,
        "-m",
        "scripts.launchers.llamacpp.llamacpp_terminal",
        "--cwd",
        str(conf.build_dir),
        "--startup-marker",
        str(startup_marker),
        "--log-file",
        str(monitor.log_file),
        "--",
        *cmd,
    ]

    proc = launch_fn(
        terminal_cmd,
        title="LlamaCpp Server",
        cwd=str(project_cfg.BASE_DIR),
        kill_ports=port if clear_port else None,
        mode=mode,
        env=gpu_selection.resolve_env(conf.build_env),
    )

    try:
        if not monitor.wait_ready(port, proc):
            code = proc.poll()
            print(
                "\n[llm] server exited before it was ready."
                if code is not None
                else "\n[llm] server timed out waiting for ready."
            )

            if monitor.log_file.is_file():
                print("\n".join(monitor.log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-30:]))

            if code is not None:
                raise RuntimeError(f"llama-server exited with code {code}; see {monitor.log_file}")
            raise TimeoutError(f"llama-server did not become ready on port {port}; see {monitor.log_file}")

        if baseline is not None:
            spill = conf.dense_spill_refusal(baseline, get_gpu_memory_snapshot())
            if spill:
                raise SystemExit(spill)

        _warmup(conf, preload=preload)
        print_ready("llm", port=port, args=cmd, profile=conf.name, model=conf.model.name)
        startup_marker.touch()
    except BaseException:
        report_exit(proc, "llama.cpp server")
        kill(proc.pid)
        proc.wait(timeout=10)
        raise
    return proc


def _sample_vram(
    stop: threading.Event, peak: dict[str, float], pid: int, snapshotter: Callable[[int], Any] | None = None
) -> None:
    """Follow total GPU use while the request runs, because the load peak is the fit question."""
    read = get_gpu_memory_snapshot if snapshotter is None else snapshotter
    while not stop.wait(0.2):
        snapshot = read(pid)
        if snapshot is not None:
            peak["used"] = max(peak["used"], snapshot.used_mb)
            if snapshot.total_mb is not None:
                peak["total"] = snapshot.total_mb


def _probe(
    conf: LlamaConfig,
    prompt: str = "Write a short sentence about the sea.",
    max_tokens: int = 48,
    *,
    launcher: Callable[..., Any] | None = None,
    requester: Callable[..., Any] | None = None,
    snapshotter: Callable[[int], Any] | None = None,
    killer: Callable[..., Any] | None = None,
) -> int:
    """Start the profile's server, send one request, report the reply, timings and peak VRAM, then stop it."""
    launch_fn = launch if launcher is None else launcher
    try:
        process = launch_fn(conf=conf, clear_port=False)
    except (OSError, TimeoutError, RuntimeError) as error:
        print(f"[FAIL] {conf.name} did not start: {error}")
        return 1
    peak = {"used": 0.0, "total": 0.0}
    stop = threading.Event()
    sampler = threading.Thread(target=_sample_vram, args=(stop, peak, process.pid, snapshotter), daemon=True)
    sampler.start()
    post = requests.post if requester is None else requester
    kill = kill_process_tree if killer is None else killer
    try:
        response = post(
            f"{base_cfg.llama_base_url(conf.port)}/chat/completions",
            json={
                "model": conf.alias,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "temperature": 0,
            },
            timeout=600,
        )
        if response.status_code != 200:
            print(f"[FAIL] {conf.name}: {response.status_code} {response.text[:300]}")
            return 1
        body = response.json()
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        message = (body.get("choices") or [{}])[0].get("message") or {}
        usage = body.get("usage") or {}
        timings = body.get("timings") or {}
        print(
            f"[OK] {conf.name}: {usage.get('completion_tokens', 0)} tokens, {timings.get('predicted_per_second', 0):.1f} tok/s"
        )
        if timings.get("prompt_per_second"):
            print(f"  [INFO] prefill: {timings['prompt_per_second']:.1f} tok/s")
        if timings.get("draft_n"):
            print(f"  [INFO] draft {timings.get('draft_n')} tokens, {timings.get('draft_n_accepted')} accepted")
        print(f"  [INFO] reply: {str(message.get('content') or '').strip()[:300]}")
        return 0
    finally:
        stop.set()
        sampler.join(timeout=2)
        if peak["used"]:
            total = f" of {_mib_text(peak['total'])}" if peak["total"] else ""
            used = _mib_text(peak["used"], decimals=2)
            print(f"  [INFO] vram: {used} used{total}")
        kill(process.pid, ports=conf.port)


def _probe_main(argv: list[str], *, runner: Callable[[LlamaConfig], int] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="llamacpp --probe", description=_probe.__doc__)
    parser.add_argument("--probe", action="store_true", help="Run the profile once and exit")
    parser.add_argument("--ini-profile", default=None, help="Profile to probe (default: the configured active profile)")
    parser.add_argument("--llama-cpp-build", default=None, help="Named build to probe (default: the coding build)")
    parser.add_argument("--port", type=int, default=None, help="Port for the probe (default: the service port)")
    parser.add_argument("--ini-set", action="append", default=[], metavar="KEY=VALUE", help="Override any INI key")
    args = parser.parse_args(argv)
    overrides = _parse_kv_list(args.ini_set)
    config = LlamaConfig(args.ini_profile, build_name=args.llama_cpp_build, ini_overrides=overrides, port=args.port)
    run = _probe if runner is None else runner
    return run(config)


def main() -> None:
    if "--probe" in sys.argv[1:]:
        raise SystemExit(_probe_main(sys.argv[1:]))
    run_console_launcher(launch)


if __name__ == "__main__":
    main()
