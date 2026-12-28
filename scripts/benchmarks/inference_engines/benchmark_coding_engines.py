"""Coding-engine benchmark: prefill, decode and time to first token on one prompt set."""

import argparse
import contextlib
import statistics
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from scripts.benchmarks.coding_agent.shared.benchmark_requests import stream_chat, stream_metrics
from scripts.benchmarks.coding_agent.strata_profiles import PREFIX
from scripts.benchmarks.shared import rerun
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import report_run
from scripts.config import launcher_base as base_cfg
from scripts.config.llamacpp.profiles import LLAMACPP_PROFILES
from scripts.config.shared import contexts
from scripts.launchers import launch_util
from scripts.launchers.llamacpp.llamacpp import LlamaConfig
from scripts.launchers.runtime import gpu_selection
from scripts.launchers.runtime.gpu_memory import get_gpu_memory_snapshot
from scripts.shared import consent
from scripts.shared.execution_context import require_native_execution
from scripts.shared.timing import timed
from scripts.shared.wait import http_ready, wait_ready

CODING_TASKS: dict[str, str] = {
    "implement": "Add a pure function `chunk(text, limit)` that splits on whitespace without exceeding `limit`.",
    "refactor": (
        "Rewrite this as a small class with one responsibility:\n\n"
        "def load(path):\n    ...\n\ndef save(path, data):\n    ..."
    ),
}

SYSTEM = "You are a concise coding assistant. Answer with code first, then one short paragraph."
NONCE = "\n\n[benchmark screen, request {index}]"
TIMING_FIELDS = ("prompt_n", "prompt_ms", "predicted_n", "predicted_ms", "draft_n", "draft_n_accepted")


@dataclass(frozen=True)
class Connection:
    base_url: str
    api_key: str


@dataclass
class EngineSession:
    """What a run covers: an endpoint, and a process only when it started one."""

    name: str
    connection: Connection
    model: str
    features: str = ""
    process: subprocess.Popen[Any] | None = None
    startup_seconds: float | None = None
    log_file: Path | None = None
    spill_check: Callable[[], str] | None = None

    def stop(self) -> None:
        if self.process is None:
            return
        if self.process.poll() is None:
            launch_util.kill_process_tree(self.process.pid)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.process.wait(timeout=15)


def _llamacpp_session(args: argparse.Namespace, output: RunPaths) -> EngineSession:
    """the ladder choice is applied here, so the profile keeps its own default."""
    profiles = dict(LLAMACPP_PROFILES)
    if args.profile not in profiles:
        raise ValueError(f"Unknown profile {args.profile}; choose from {', '.join(sorted(profiles))}")
    config = LlamaConfig(args.profile, build_name=args.build, profiles=profiles, context_size=args.context_size)
    baseline = get_gpu_memory_snapshot() if config.dense_guard_applies else None
    refusal = config.dense_fit_refusal(baseline)
    if refusal:
        raise ValueError(refusal)
    spill_check: Callable[[], str] | None = None
    if baseline is not None:

        def _check_spill() -> str:
            return config.dense_spill_refusal(baseline, get_gpu_memory_snapshot())

        spill_check = _check_spill

    log_file = output.logs / "llama-server.log"
    process = launch_util.launch_process(
        config.build_cmd(log_file),
        "Coding engine benchmark",
        cwd=str(config.build_dir),
        kill_ports=config.port,
        mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(log_file),
        env=gpu_selection.resolve_env(config.build_env),
    )
    return EngineSession(
        name="llamacpp",
        connection=Connection(f"http://127.0.0.1:{base_cfg.LLAMACPP_SERVICE.port}/v1", ""),
        model=Path(profiles[args.profile].model).name,
        features=f"build {args.build or base_cfg.llamacpp_build('coding')}; profile {args.profile}",
        process=process,
        log_file=log_file,
        spill_check=spill_check,
    )


def _endpoint_session(args: argparse.Namespace) -> EngineSession:
    if not args.endpoint:
        raise ValueError("--endpoint URL is required for --engine endpoint")
    base = args.endpoint.rstrip("/")
    if not base.endswith("/v1"):
        base += "/v1"
    return EngineSession(
        name="endpoint",
        connection=Connection(base, args.api_key),
        model=args.model,
        features=f"existing OpenAI-compatible server at {args.endpoint}",
    )


def _conversation(task: str, context: str, suffix: str = "") -> list[dict[str, str]]:
    content = f"{context}\n\n{task}" if context else task
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content + suffix}]


def _request_body(
    model: str, messages: list[dict[str, str]], tokens: int, temperature: float | None = None, seed: int = 42
) -> dict[str, Any]:
    """One request body. Sampling comes from the profile unless the run names a temperature.

    A profile's `.ini` is the model's declared preset, so it is the default here: forcing greedy decoding
    silently measured every model at someone else's setting.
    """
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": tokens,
        "seed": seed,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if temperature is not None:
        body["temperature"] = temperature
    return body


def _task_rows(session: EngineSession, args: argparse.Namespace, context: str) -> dict[str, Any]:
    """the nonce leads the context, not the task: a tail-only change leaves the shared.

      prefix cached, so tasks after the first would report a cache hit as cold prefill.
    one unmeasured request warms the shared prefix and the draft model. Without it the
      first measured sample carries the ramp and pulls the reported rate down
    """
    model = session.model or "default"
    prompt = _conversation("Reply with the word ready.", "")
    body = _request_body(model, prompt, 8, temperature=args.temperature, seed=args.seed)
    stream_chat(session.connection, body, timeout=args.timeout)
    cold: dict[str, dict[str, Any]] = {}
    warm: dict[str, list[dict[str, Any]]] = {}
    for index, (label, task) in enumerate(CODING_TASKS.items()):
        prompt = _conversation(task, context)
        body = _request_body(
            model,
            _conversation(task, NONCE.format(index=index) + context),
            8,
            temperature=args.temperature,
            seed=args.seed,
        )
        cold[label] = stream_chat(session.connection, body, timeout=args.timeout)
        cold_rate = (cold[label].get("native_timings") or {}).get("prompt_per_second")
        print(f"  {label}: cold prefill {cold_rate} tok/s", flush=True)
        stream_chat(
            session.connection,
            _request_body(model, prompt, args.tokens, temperature=args.temperature, seed=args.seed),
            timeout=args.timeout,
        )
        warm[label] = []
        for sample in range(args.repeats):
            body = _request_body(model, prompt, args.tokens, temperature=args.temperature, seed=args.seed)
            warm[label].append(stream_chat(session.connection, body, timeout=args.timeout))
            metrics = stream_metrics(warm[label])
            print(
                f"  {label} sample {sample + 1}/{args.repeats}: "
                f"prefill {metrics['prefill_tokens_per_second']} tok/s, "
                f"decode {metrics['decode_tokens_per_second']} tok/s, "
                f"TTFT {metrics['ttft_seconds']} s",
                flush=True,
            )
    return {"cold": cold, "warm": warm}


def _sample_spread(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Median and range of one task's samples. Pooling the totals hides how far apart they are."""
    rates = [stream_metrics([row]) for row in samples]
    decode = [rate["decode_tokens_per_second"] for rate in rates if rate["decode_tokens_per_second"] is not None]
    ttft = [rate["ttft_seconds"] for rate in rates if rate["ttft_seconds"] is not None]
    if not decode:
        return {"decode_median": None, "decode_min": None, "decode_max": None, "ttft_median": None}
    return {
        "decode_median": round(statistics.median(decode), 1),
        "decode_min": round(min(decode), 1),
        "decode_max": round(max(decode), 1),
        "ttft_median": round(statistics.median(ttft), 3) if ttft else None,
    }


def _summarize(rows: dict[str, Any]) -> dict[str, Any]:
    """only the cold request fills the whole prompt. A warm sample prefills the cache miss.

    alone, so a warm prefill rate would report a
    four-token latency as throughput.
    """
    cold = stream_metrics(list(rows["cold"].values()))
    warm = stream_metrics([row for samples in rows["warm"].values() for row in samples])
    per_task = {label: _sample_spread(samples) for label, samples in rows["warm"].items()}
    medians = [task["decode_median"] for task in per_task.values() if task["decode_median"] is not None]
    ttfts = [task["ttft_median"] for task in per_task.values() if task["ttft_median"] is not None]
    return {
        "cold_prefill_tokens_per_second": cold["prefill_tokens_per_second"],
        "cold_prefill_seconds": cold["prefill_seconds"],
        "decode_tokens_per_second": round(statistics.median(medians), 1) if medians else None,
        "decode_range": (
            (
                min(task["decode_min"] for task in per_task.values()),
                max(task["decode_max"] for task in per_task.values()),
            )
            if medians
            else None
        ),
        "ttft_seconds": round(statistics.median(ttfts), 3) if ttfts else None,
        "draft_acceptance": warm["draft_acceptance"],
        "prompt_tokens": statistics.median(
            (row.get("usage") or {}).get("prompt_tokens", 0) for row in rows["cold"].values()
        ),
        "tasks": len(rows["cold"]),
        "samples": sum(len(samples) for samples in rows["warm"].values()),
        "per_task": per_task,
    }


def _request_record(row: dict[str, Any]) -> dict[str, Any]:
    """The fields a reader needs. A raw stream record is much larger."""
    timings = row.get("native_timings") or {}
    return {
        "seconds": row.get("seconds"),
        "ttft_seconds": row.get("first_token_seconds"),
        "usage": row.get("usage") or {},
        "native_timings": {key: timings.get(key) for key in TIMING_FIELDS},
        "finished": row.get("finished"),
    }


def _run_engine(args: argparse.Namespace, output: RunPaths, context: str) -> dict[str, Any]:
    session = _llamacpp_session(args, output) if args.engine == "llamacpp" else _endpoint_session(args)
    try:
        if session.process is not None:
            started = time.perf_counter()
            parts = urlsplit(session.connection.base_url)
            health = f"{parts.scheme}://{parts.netloc}/health"
            wait_ready(
                lambda: http_ready(health, timeout=2),
                args.startup_timeout,
                label=session.name,
                process=session.process,
                interval=0.5,
            )
            session.startup_seconds = time.perf_counter() - started
        if session.spill_check is not None:
            refusal = session.spill_check()
            if refusal:
                raise ValueError(refusal)
        rows = _task_rows(session, args, context)
        result = _summarize(rows)
        result.update(
            {
                "engine": session.name,
                "model": session.model,
                "features": session.features,
                "startup_seconds": session.startup_seconds,
                "cold_requests": {label: _request_record(row) for label, row in rows["cold"].items()},
                "warm_requests": {
                    label: [_request_record(row) for row in samples] for label, samples in rows["warm"].items()
                },
            }
        )
        return result
    finally:
        session.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Coding-engine prefill, decode and TTFT benchmark")
    parser.add_argument("--engine", choices=("llamacpp", "endpoint"), default="llamacpp")
    parser.add_argument("--profile", default="qwen4", help="llama.cpp profile (--engine llamacpp)")
    parser.add_argument("--build", default=None, help="llama.cpp build (default: the active build)")
    parser.add_argument("--endpoint", default=None, help="OpenAI-compatible base URL (--engine endpoint)")
    parser.add_argument("--api-key", default="", help="Bearer token for --endpoint")
    parser.add_argument("--model", default="", help="Model name a server requires in the request body")
    parser.add_argument("--tokens", type=int, default=128, help="Tokens generated per measured request")
    parser.add_argument("--repeats", type=int, default=3, help="Warm measured requests per task")
    parser.add_argument(
        "--context-size",
        type=int,
        choices=contexts.LADDER,
        default=contexts.REPO_WORK,
        help="Prompt context: 32768 initial screen, 131072 repo-light, 262144 repo-medium, 524288 repo-heavy",
    )
    parser.add_argument("--context", choices=("prefix", "none"), default="prefix", help="Code context before each task")
    parser.add_argument("--startup-timeout", type=float, default=180)
    parser.add_argument("--timeout", type=float, default=600, help="Per-request timeout in seconds")
    parser.add_argument(
        "--temperature",
        type=float,
        default=None,
        help="Override the profile's sampling temperature. Default uses the profile's .ini.",
    )
    parser.add_argument("--seed", type=int, default=42, help="sampling seed recorded in every request")
    parser.add_argument("--rerun", action="store_true", help="Repeat an identical recorded arm")
    args = parser.parse_args()
    measurement = {key: value for key, value in vars(args).items() if key != "rerun"}
    rerun.check("benchmark_coding_engines", measurement, rerun=args.rerun)

    context_info = require_native_execution("coding-engine benchmark") if args.engine == "llamacpp" else {}
    if args.engine == "llamacpp" and launch_util.llama_server_running():
        raise RuntimeError("Existing llama.cpp session retained; close it before a local run")
    output = BenchmarkPaths(__file__).new_run()
    context = PREFIX if args.context == "prefix" else ""
    with report_run(
        output,
        "llm/benchmark_coding_engines",
        "llm-inference",
        settings={
            "execution_context": context_info,
            "arguments": vars(args),
            "contract": f"{len(CODING_TASKS)} coding tasks ({', '.join(CODING_TASKS)}), "
            + (
                f"request temperature {args.temperature}, "
                if args.temperature is not None
                else "sampling temperature from the profile, "
            )
            + f"seed {args.seed}, server-native timings",
            "context": "strata_profiles PREFIX (100 Python functions)" if context else "none",
        },
    ) as report:
        started = time.perf_counter()
        result = _run_engine(args, output, context)
        result["wall_seconds"] = time.perf_counter() - started
        report.results.append(result)
        report.save(output)
        lines = [
            f"engine: {result['engine']}  model: {result['model']}",
            f"features: {result['features']}",
            f"startup: {result['startup_seconds']} s",
            f"cold prefill: {result['cold_prefill_tokens_per_second']} tok/s "
            f"({result['cold_prefill_seconds']} s for {result['prompt_tokens']} prompt tokens)",
            f"decode: {result['decode_tokens_per_second']} tok/s (median of task medians)",
            f"decode range: {result['decode_range']}",
            f"TTFT: {result['ttft_seconds']} s",
            f"draft acceptance: {result['draft_acceptance']}",
        ]
        lines += [
            f"  {label}: decode {task['decode_median']} tok/s ({task['decode_min']}-{task['decode_max']}), "
            f"TTFT {task['ttft_median']} s"
            for label, task in result["per_task"].items()
        ]
        summary = output.artifacts / "summary.txt"
        summary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))
        print(f"[OK] summary: {summary}")
    rerun.record("benchmark_coding_engines", measurement)


if __name__ == "__main__":
    consent.require(BENCHMARK_SECONDS)
    with timed("llm/benchmark_coding_engines"):
        main()
