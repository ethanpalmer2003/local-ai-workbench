"""Pi is the only coding client this repository benchmarks by default. The other three keep their.

  wiring so a screen can name one with --clients, but a run without that flag measures Pi alone.
launcher profiles, so a screen can name any registered profile directly
"""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from scripts.benchmarks.coding_agent.shared.agent_results import Result, client_sources, save_results
from scripts.benchmarks.coding_agent.shared.benchmark_backends import (
    BenchmarkEndpoint,
    backend_endpoint,
    benchmark_llama_config,
    preflight,
)
from scripts.benchmarks.coding_agent.shared.benchmark_requests import BenchmarkRelay, summarize_requests, warmup
from scripts.benchmarks.coding_agent.shared.framework_tasks import TASKS, CodingTask
from scripts.benchmarks.coding_agent.shared.polyglot_tasks import load_tasks
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS, BenchmarkLifecycle
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import BENCHMARK_REASONING_EFFORT, report_run
from scripts.benchmarks.shared.vram import BenchmarkVram
from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.config.llamacpp.profiles import LLAMACPP_PROFILES
from scripts.config.shared import contexts
from scripts.launchers import coding_clients, launch_util
from scripts.launchers.llamacpp import llamacpp, llamacpp_coding
from scripts.launchers.runtime.service_identity import endpoint_identity
from scripts.shared import consent
from scripts.shared.alternation import measured_order
from scripts.shared.execution_context import require_native_execution
from scripts.shared.json_values import object_value
from scripts.shared.tables import render_table
from scripts.shared.timing import timed

CLIENTS = ("pi", "littlecoder", "ohmypi", "nanocoder")
DEFAULT_CLIENTS = ("pi",)
PROFILES = dict(LLAMACPP_PROFILES)


@dataclass(frozen=True)
class _MatrixHooks:
    preflight: Callable[..., Any] | None = None
    endpoint: Callable[..., Any] | None = None
    memory: Callable[..., Any] | None = None
    identity: Callable[..., Any] | None = None
    warmup: Callable[..., Any] | None = None
    relay: Callable[..., Any] | None = None
    listening: Callable[[int], list[int]] | None = None
    task_runner: Callable[..., Any] | None = None
    saver: Callable[..., Any] | None = None


def configure_python_env(env: dict[str, str]) -> None:
    """Put this repository's interpreter first on PATH for a child agent."""
    env["PATH"] = str(project_cfg.VENV_PYTHON.parent) + os.pathsep + env.get("PATH", "")
    env["VIRTUAL_ENV"] = str(project_cfg.VENV_PYTHON.parent.parent)
    env["PYTHONIOENCODING"] = "utf-8"


def client_command(
    name: str,
    conf: llamacpp.LlamaConfig,
    endpoint: BenchmarkEndpoint | None = None,
    state_dir: Path | None = None,
    pi_extensions: bool = False,
    *,
    sources: Mapping[str, agent_settings.SharedStartupRequestCodingClientSettings] | None = None,
) -> tuple[list[str], dict[str, str]]:
    source = (client_sources() if sources is None else sources)[name]
    if name == "pi" and not pi_extensions and state_dir is None:
        raise ValueError("Extension-free Pi benchmarks require isolated state")
    client = _isolated_client(source, state_dir) if state_dir else source
    if name == "pi" and not pi_extensions:
        client = replace(client, packages=(), extensions=(), additional_tools=(), cli_args=("--no-extensions",))
    provider = endpoint.provider() if endpoint else None
    provider_name = endpoint.backend if endpoint else "llamacpp"
    if name == "ohmypi":
        cmd, env = (
            coding_clients.prepare_ohmypi(conf, provider, provider_name, client)
            if endpoint
            else coding_clients.prepare_ohmypi(conf)
        )
        return [*cmd, "--no-title", "--auto-approve", "--mode", "json", "-p"], env
    if name == "nanocoder":
        cmd, env = (
            coding_clients.prepare_nanocoder(conf, provider, provider_name, client)
            if endpoint
            else coding_clients.prepare_nanocoder(conf)
        )
        return [*cmd, "--plain", "--json", "--trust-directory", "--mode", "yolo", "run"], env
    env = (
        llamacpp_coding.prepare_pi_env(client, seed_dir=client.agent_dir)
        if state_dir
        else llamacpp_coding.prepare_pi_env(client)
    )
    if name == "pi" and not pi_extensions:
        settings_path = client.agent_dir / "settings.json"
        loaded = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.is_file() else {}
        settings = object_value(loaded, str(settings_path))
        settings["packages"] = []
        settings.pop("defaultTools", None)
        settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    if name == "littlecoder":
        env["LITTLE_CODER_MODELS_FILE"] = str(client.agent_dir / "models.json")
    if endpoint:
        path = client.agent_dir / "models.json"
        loaded = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        data = object_value(loaded, str(path))
        data.setdefault("providers", {})[provider_name] = provider
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        cmd = [
            client.runtime_cmd,
            str(client.entry),
            *client.cli_args,
            "--provider",
            provider_name,
            "--model",
            endpoint.model,
        ]
    else:
        cmd = llamacpp_coding.pi_command(conf, client)
    if name != "pi":
        cmd.append("--no-update-check")
    return [*cmd, "--mode", "json", "-p"], env


def _isolated_client(
    source: agent_settings.SharedStartupRequestCodingClientSettings, state_dir: Path
) -> agent_settings.SharedStartupRequestCodingClientSettings:
    state_dir.mkdir(parents=True, exist_ok=True)
    for name in ("settings.json", "keybindings.json", "skills", "extensions"):
        original = source.agent_dir / name
        target = state_dir / name
        if original.is_dir():
            shutil.copytree(original, target, dirs_exist_ok=True)
        elif original.is_file():
            shutil.copy2(original, target)
    return replace(source, agent_dir=state_dir)


def _grade(task: CodingTask, workspace: Path, output: Path, *, runner: Callable[..., Any] | None = None) -> bool:
    """verifier source stays outside the agent's working directory."""
    execute = subprocess.run if runner is None else runner
    try:
        result = execute(
            [str(project_cfg.VENV_PYTHON), "-X", "utf8", "-c", task.checks],
            cwd=workspace,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        output.write_text("Verifier exceeded its 30-second timeout.\n", encoding="utf-8")
        return False
    output.write_text(result.stdout + result.stderr, encoding="utf-8")
    return result.returncode == 0


def _detail_line(usage: dict[str, Any]) -> str:
    """Append whatever native timing the backend reported. Never fake a zero."""
    parts = []
    if usage["ttft_seconds"] is not None:
        parts.append(f"ttft {usage['ttft_seconds']:.1f}s")
    if usage["prefill_tokens_per_second"] is not None:
        parts.append(f"prefill {usage['prefill_tokens_per_second']:.0f} tok/s")
    if usage["decode_tokens_per_second"] is not None:
        parts.append(f"decode {usage['decode_tokens_per_second']:.1f} tok/s")
    if usage["draft_acceptance"] is not None:
        parts.append(f"draft {usage['draft_acceptance']:.0%}")
    return "".join(f"; {part}" for part in parts)


def _run_task(
    client: str,
    task: CodingTask,
    repeat: int,
    output: RunPaths,
    conf: llamacpp.LlamaConfig,
    timeout: float | None,
    max_turns: int = 12,
    relay: BenchmarkRelay | None = None,
    pi_extensions: bool = False,
    *,
    command_builder: Callable[..., Any] | None = None,
    process_spawner: Callable[..., Any] | None = None,
    killer: Callable[..., Any] | None = None,
    grader: Callable[..., Any] | None = None,
) -> Result:
    backend = relay.endpoint.backend if relay else "llamacpp"
    folder = output.artifacts / backend / client / task.name / str(repeat)
    logs = output.logs / backend / client / task.name / str(repeat)
    logs.mkdir(parents=True)
    workspace = folder / "workspace"
    workspace.mkdir(parents=True)
    for name, text in task.files.items():
        (workspace / name).write_text(text, encoding="utf-8", newline="\n")
    (folder / "task-spec.json").write_text(json.dumps(asdict(task), indent=2) + "\n", encoding="utf-8")
    instructions = (
        "# Benchmark Workspace\n\n- Modify only task source files in this directory.\n"
        "- Fix the requested behavior; do not ask for confirmation.\n"
        "- No package installs, network access, or background processes.\n"
        "- Source edits and focused tests here are authorized.\n"
    )
    (workspace / "AGENTS.md").write_text(instructions, encoding="utf-8")
    label = f"{backend}/{client}/{task.name}/{repeat}"
    build_command = client_command if command_builder is None else command_builder
    if relay:
        relay.task = label
        cmd, env = build_command(client, conf, relay.client_endpoint(), folder / "agent-state", pi_extensions)
    else:
        cmd, env = build_command(client, conf, state_dir=folder / "agent-state", pi_extensions=pi_extensions)
    if client == "pi" and not pi_extensions:
        for extension in agent_settings.PI_CLIENT.extensions:
            cmd.extend(["--extension", str(extension)])
    if client == "nanocoder":
        env["NANOCODER_MAX_TURNS"] = str(max_turns)
    else:
        env["HARNESS_BENCHMARK_MAX_TURNS"] = str(max_turns)
        cmd.extend(["--extension", str(Path(__file__).with_name("turn_budget.mjs"))])
    configure_python_env(env)
    env.pop("PYTHONHOME", None)
    prompt = task.prompt + " Edit the files in the working directory, then stop. Do not merely show a proposed patch."
    if any(name.endswith("_test.py") for name in task.files):
        test_command = f'"{project_cfg.VENV_PYTHON.as_posix()}" -m unittest discover -p "*_test.py" -v'
        prompt += f" Run the provided tests with: {test_command}. No pytest installation is needed."
    prompt += " Once the tests pass, reply only Done and stop."
    print(f"[RUN] {client}/{task.name}/{repeat}", flush=True)
    started = time.perf_counter()
    timed_out = False
    spawn = subprocess.Popen if process_spawner is None else process_spawner
    kill = launch_util.kill_process_tree if killer is None else killer
    with (logs / "agent.log").open("wb") as log:
        process = spawn(
            [*cmd, prompt], cwd=workspace, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            returncode = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill(process.pid)
            returncode = process.wait(timeout=10)
        finally:
            if process.poll() is None:
                kill(process.pid)
                process.wait(timeout=10)
    seconds = time.perf_counter() - started
    if relay:
        relay.cancel_task(label)
    check = _grade if grader is None else grader
    tests_passed = check(task, workspace, logs / "checks.log")
    passed = tests_passed and returncode == 0 and not timed_out
    records = relay.task_records(label) if relay else []
    (logs / "requests.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    usage = summarize_requests(records)
    tokens = usage["total_tokens"] if usage["usage_complete"] else "unavailable/incomplete"
    print(
        f"[{'OK' if passed else 'FAIL'}] {backend}/{client}/{task.name}: {seconds:.1f}s; tokens: {tokens}"
        f"{_detail_line(usage)}",
        flush=True,
    )
    return Result(
        client,
        task.name,
        repeat,
        passed,
        seconds,
        returncode,
        timed_out,
        str(workspace),
        tests_passed,
        max_turns,
        backend=backend,
        model=relay.endpoint.model if relay else conf.alias,
        pi_extensions=pi_extensions if client == "pi" else False,
        **usage,
    )


def _run_round_tasks(
    args: argparse.Namespace,
    tasks: list[CodingTask],
    conf: llamacpp.LlamaConfig,
    output: RunPaths,
    results: list[Result],
    metadata: list[dict[str, Any]],
    relay: BenchmarkRelay,
    memory: BenchmarkVram,
    repeat: int,
    hooks: _MatrixHooks,
) -> None:
    runner = _run_task if hooks.task_runner is None else hooks.task_runner
    saver = save_results if hooks.saver is None else hooks.saver
    for task in tasks:
        for client in measured_order(args.clients, repeat - 1):
            memory.stage = f"{client}/{task.name}/{repeat}"
            results.append(
                runner(
                    client,
                    task,
                    repeat,
                    output,
                    conf,
                    args.timeout,
                    args.max_turns,
                    relay,
                    pi_extensions=getattr(args, "pi_extensions", False),
                )
            )
            saver(output.artifacts, results, conf, metadata)


def _run_backend_round(
    args: argparse.Namespace,
    tasks: list[CodingTask],
    conf: llamacpp.LlamaConfig,
    output: RunPaths,
    execution_context: dict[str, Any],
    results: list[Result],
    metadata: list[dict[str, Any]],
    settings: dict[str, Any],
    backend: str,
    repeat: int,
    hooks: _MatrixHooks,
) -> None:
    endpoint_factory = backend_endpoint if hooks.endpoint is None else hooks.endpoint
    memory_factory = BenchmarkVram if hooks.memory is None else hooks.memory
    identity = endpoint_identity if hooks.identity is None else hooks.identity
    warmup_fn = warmup if hooks.warmup is None else hooks.warmup
    relay_factory = BenchmarkRelay if hooks.relay is None else hooks.relay
    listening = launch_util.listening_process_ids if hooks.listening is None else hooks.listening
    backend_output = RunPaths(output.root / backend / f"round-{repeat}")
    backend_output.create()
    with (
        memory_factory(backend_output, execution_context) as memory,
        endpoint_factory(backend, conf, backend_output, args.strata_config) as endpoint,
    ):
        endpoint.max_tokens = args.max_output_tokens
        if endpoint.context_window != args.context_size:
            raise RuntimeError(
                f"{backend} reports context {endpoint.context_window}, requested {args.context_size}; comparison stopped."
            )
        entry = {
            "backend": backend,
            "model": endpoint.model,
            "repeat": repeat,
            "effective_context": endpoint.context_window,
            "request_settings": settings,
            "max_output_tokens": endpoint.max_tokens,
            "vram_report": str(backend_output.artifacts / "vram.json"),
            **endpoint.metadata,
        }
        metadata.append(entry)
        memory.watch_backend(backend, listening(urlsplit(endpoint.base_url).port or 80))
        memory.stage = "warmup"
        lifecycle = BenchmarkLifecycle(lambda: identity(urlsplit(endpoint.base_url).port or 80, endpoint.model))
        lifecycle.adopt_prepared(endpoint.metadata["startup_seconds"])
        lifecycle.warmup(lambda: entry.update(warmup=warmup_fn(endpoint)))
        entry["benchmark"] = lifecycle.record()
        with relay_factory(endpoint, settings, lifecycle=lifecycle) as relay:
            _run_round_tasks(args, tasks, conf, output, results, metadata, relay, memory, repeat, hooks)
        memory.stage = "shutdown"


def _run_matrix(
    args: argparse.Namespace,
    tasks: list[CodingTask],
    conf: llamacpp.LlamaConfig,
    output: RunPaths,
    execution_context: dict[str, Any],
    *,
    hooks: _MatrixHooks | None = None,
) -> list[Result]:
    actual = _MatrixHooks() if hooks is None else hooks
    preflight_fn = preflight if actual.preflight is None else actual.preflight
    saver = save_results if actual.saver is None else actual.saver
    preflight_fn(conf, args.backends, args.strata_config)
    results: list[Result] = []
    metadata: list[dict[str, Any]] = []
    settings = {
        "temperature": args.temperature,
        "top_p": getattr(args, "top_p", None),
        "top_k": getattr(args, "top_k", None),
        "min_p": getattr(args, "min_p", None),
        "thinking": args.thinking,
        "reasoning_budget": args.reasoning_budget,
        "seed": args.seed,
    }
    try:
        for repeat in range(1, args.repeats + 1):
            for backend in measured_order(args.backends, repeat - 1):
                _run_backend_round(
                    args, tasks, conf, output, execution_context, results, metadata, settings, backend, repeat, actual
                )
    finally:
        saver(output.artifacts, results, conf, metadata)
    return results


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compare Strata and llama.cpp models across coding clients on identical tasks."
    )
    parser.add_argument(
        "--clients", nargs="+", choices=CLIENTS, default=list(DEFAULT_CLIENTS), help="coding client to run"
    )
    parser.add_argument(
        "--pi-extensions",
        action="store_true",
        help="Enable configured Pi extensions. Default: disable optional extensions on both backends.",
    )
    parser.add_argument("--backends", nargs="+", choices=("llamacpp", "strata", "avalon"), default=["llamacpp"])
    parser.add_argument(
        "--strata-config", type=Path, help="Prepared Strata model configuration. Default: the tracked Strata profile."
    )
    parser.add_argument("--profile", choices=sorted(PROFILES), default="inkling")
    parser.add_argument("--build", choices=sorted(base_cfg.LLAMACPP_BUILDS))
    parser.add_argument(
        "--context-size",
        type=int,
        choices=contexts.LADDER,
        default=contexts.QUICK,
        help="Prompt context: 32768 quick, 131072 repo-light, 262144 repo-medium, 524288 repo-heavy",
    )
    parser.add_argument("--max-output-tokens", type=int, default=16384)
    parser.add_argument(
        "--temperature",
        type=float,
        default=None,
        help="Override the profile's sampling temperature. Omitted uses the profile preset.",
    )
    parser.add_argument("--top-p", type=float, default=None, help="Sampling cutoff. Omitted leaves the server default.")
    parser.add_argument("--top-k", type=int, default=None, help="Sampling cutoff. Zero disables it.")
    parser.add_argument("--min-p", type=float, default=None, help="Sampling floor. Omitted leaves the server default.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--suite", choices=("polyglot", "local"), default="polyglot")
    parser.add_argument("--tasks", nargs="+")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--thinking", choices=("default", "medium", "low", "off"), default=BENCHMARK_REASONING_EFFORT)
    parser.add_argument("--timeout", type=float, help="Optional wall-clock timeout. Disabled by default.")
    parser.add_argument("--max-turns", type=int, default=12)
    parser.add_argument("--reasoning-budget", type=int, default=2048, help="Thinking tokens per response")
    parser.add_argument(
        "--server-verbosity", type=int, help="Native server log verbosity. Four records GPU allocations."
    )
    parser.add_argument("--list", action="store_true", help="list tasks without starting models")
    return parser


def _select_tasks(parser: argparse.ArgumentParser, args: argparse.Namespace) -> list[CodingTask]:
    available = load_tasks() if args.suite == "polyglot" else TASKS
    if args.tasks and set(args.tasks) - {task.name for task in available}:
        parser.error("Unknown task for the selected suite")
    return [task for task in available if not args.tasks or task.name in args.tasks]


def _validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.max_turns < 1:
        parser.error("--max-turns must be positive")
    if args.context_size < 4096 or not 1 <= args.max_output_tokens < args.context_size:
        parser.error("Context must be at least 4096, with a positive output cap smaller than context")
    temperature_out_of_range = args.temperature is not None and not 0 <= args.temperature <= 2
    if args.reasoning_budget < 0 or temperature_out_of_range:
        parser.error("Reasoning budget must be nonnegative; temperature must be 0..2 when given")
    if not 1 <= args.seed <= 2147483647:
        parser.error("Seed must be 1..2147483647 for both backends")
    if args.thinking == "off":
        args.reasoning_budget = 0
    if len(set(args.backends)) != len(args.backends) or len(set(args.clients)) != len(args.clients):
        parser.error("Backends and clients must not contain duplicates")
    if args.timeout is not None and args.timeout <= 0:
        parser.error("--timeout must be positive")


def _server_overrides(args: argparse.Namespace) -> dict[str, str]:
    overrides: dict[str, str] = (
        {"reasoning": "off", "reasoning-budget": "0"}
        if args.thinking == "off"
        else {"reasoning-effort": args.thinking}
        if args.thinking != "default"
        else {}
    )
    overrides.setdefault("reasoning-budget", str(args.reasoning_budget))
    overrides["ctx-size"] = str(args.context_size)
    overrides["host"] = "127.0.0.1"
    if args.server_verbosity is not None:
        overrides["log-verbosity"] = str(args.server_verbosity)
    return overrides


def _print_client_summary(results: list[Result]) -> None:
    for backend, client in dict.fromkeys((result.backend, result.client) for result in results):
        rows = [result for result in results if result.client == client and result.backend == backend]
        passing = [result.seconds for result in rows if result.passed]
        median = f"{statistics.median(passing):.1f}s" if passing else "n/a"
        print(
            f"[INFO] {backend}/{client}: {sum(result.passed for result in rows)}/{len(rows)} passed; median passing time {median}"
        )


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()
    tasks = _select_tasks(parser, args)
    if args.list:
        if tasks:
            print(render_table([[task.name, task.prompt] for task in tasks], ("task", "prompt")))
        return 0
    _validate_args(parser, args)

    context = require_native_execution("Coding model benchmarks")
    print("[CONTEXT] " + json.dumps(context), flush=True)
    conf = benchmark_llama_config(_server_overrides(args), args.profile, args.build)
    output = BenchmarkPaths(__file__).new_run()
    with report_run(
        output,
        "coding_agent/shared/benchmark_agents",
        "coding-agent",
        reasoning=(
            str(conf.profile.extra_args.get("reasoning-effort", "template default"))
            if args.thinking == "default"
            else args.thinking
        ),
        settings={
            "execution_context": context,
            "backends": args.backends,
            "tasks": [task.name for task in tasks],
            "repeats": args.repeats,
            "context_size": args.context_size,
            "temperature": args.temperature,
            "top_p": getattr(args, "top_p", None),
            "top_k": getattr(args, "top_k", None),
            "min_p": getattr(args, "min_p", None),
            "seed": args.seed,
            "max_output_tokens": args.max_output_tokens,
            "max_turns": args.max_turns,
            "timeout": args.timeout,
            "reasoning_budget": args.reasoning_budget,
        },
    ) as run:
        results = _run_matrix(args, tasks, conf, output, dict(context))
        failed = any(not result.passed for result in results)
        _print_client_summary(results)
        print(f"[RESULTS] {output.artifacts}")
        if failed:
            run.status = "failed"
        return int(failed)


if __name__ == "__main__":
    consent.require(BENCHMARK_SECONDS)
    with timed("coding_agent/shared/benchmark_agents"):
        raise SystemExit(main())
