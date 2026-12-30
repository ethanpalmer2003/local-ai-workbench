"""Tokens-per-second and prefill benchmark for configured llama.cpp profiles."""

import argparse
import csv
import json
import statistics
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from scripts.benchmarks.llamacpp.trial import JsonPost, RunSeams, await_http, post_json, running_server
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS, BenchmarkLifecycle
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import BENCHMARK_REASONING_EFFORT, report_run
from scripts.benchmarks.shared.resources import snapshot_dict
from scripts.config import launcher_base as base_cfg
from scripts.config.llamacpp.profiles import ALL_LLAMACPP_PROFILES
from scripts.launchers import launch_util
from scripts.launchers.llamacpp.llamacpp import LlamaConfig
from scripts.launchers.runtime.gpu_memory import GpuMemoryMonitor
from scripts.launchers.runtime.resources import start_process_resources, stop_resource_watcher, summarize_resources
from scripts.shared import consent
from scripts.shared.execution_context import require_native_execution
from scripts.shared.timing import timed

output = RunPaths(BenchmarkPaths(__file__).output)

DEFAULT_PROMPTS: dict[str, str] = {
    "prose": "Write a concise paragraph explaining why careful benchmarking matters.",
    "code": (
        "Write a Python function `is_prime(n: int) -> bool` with a docstring "
        "and a couple of inline comments explaining the approach."
    ),
}

OVERTHINK_PROMPTS: dict[str, str] = {
    "bait": "Which is larger, 9.11 or 9.9? Answer with just the number.",
    "pelican-svg": "Generate an SVG of a pelican riding a bicycle.",
    "circle-svg": "Draw an SVG of a circle.",
}

FILLER_SENTENCE = (
    "The quick brown fox jumps over the lazy dog while the benchmark measures decode throughput at depth. "
)
MIN_PREFILL_TOKENS = 512


def _build_filler(target_tokens: int) -> str:
    if target_tokens <= 0:
        return ""
    repeats = max(1, (target_tokens * 4) // len(FILLER_SENTENCE))
    return FILLER_SENTENCE * repeats


@dataclass
class Sample:
    """prompt_tokens: - actual context depth the server processed.

    cached_tokens: - prompt tokens reused
    instead of re-read
    """

    tokens: int
    seconds: float
    tokens_per_second: float
    prompt_tokens: int = 0
    prompt_seconds: float = 0.0
    cached_tokens: int = 0

    @property
    def prompt_tokens_per_second(self) -> float:
        return self.prompt_tokens / self.prompt_seconds if self.prompt_seconds > 0 else 0.0


def _completion_request(
    base_url: str,
    prompt: str,
    n_predict: int,
    timeout: float,
    cache_prompt: bool = True,
    *,
    post: JsonPost | None = None,
) -> Sample:
    """Send one /completion request and read both rates from server-reported timings.

    - timed from `timings.prompt_ms` and `timings.predicted_ms`, so network
      latency and server startup never leak into either number
    - cache_prompt=False forces a fresh prompt processing, which is the prefill
      measurement. Cache_prompt=True reports `cache_n` for the reused prefix

    - force fixed-length generation so runs are comparable
    """
    send = post_json if post is None else post
    payload = {
        "prompt": prompt,
        "n_predict": n_predict,
        "temperature": 0.2,
        "stream": False,
        "ignore_eos": True,
        "cache_prompt": cache_prompt,
    }
    result = send(f"{base_url}/completion", payload, timeout)
    timings = result["timings"]
    tokens = int(timings["predicted_n"])
    seconds = float(timings["predicted_ms"]) / 1000.0
    if seconds <= 0:
        raise RuntimeError("Server reported zero decode time")
    return Sample(
        tokens,
        seconds,
        tokens / seconds,
        int(timings.get("prompt_n") or 0),
        float(timings.get("prompt_ms") or 0) / 1000.0,
        int(timings.get("cache_n") or 0),
    )


class ProfileRun(NamedTuple):
    """The samples, prefill samples and metrics one profile run produced."""

    results: dict[str, list[Sample]]
    prefill: dict[str, Sample]
    metrics: dict[str, Any]


@dataclass(frozen=True)
class ProfileSeams:
    output: RunPaths | None = None
    run_profile: Callable[..., ProfileRun] | None = None
    llama_running: Callable[[], bool] | None = None


def _run_profile(
    profile_name: str,
    prompts: dict[str, str],
    max_tokens: int,
    warmup_tokens: int,
    repeats: int,
    startup_timeout: float,
    request_timeout: float,
    build_name: str | None = None,
    ctx_fill: int = 0,
    *,
    paths: RunPaths | None = None,
) -> ProfileRun:
    """wait=False hands over the process, so the monitor samples the startup it would otherwise miss.

    cache_prompt=False: the warmup is also
    the prefill measurement
    """
    target = output if paths is None else paths
    context = require_native_execution("llama.cpp benchmark")

    config = LlamaConfig(
        profile_name,
        build_name=build_name,
        profiles=ALL_LLAMACPP_PROFILES,
        ini_overrides={"reasoning-effort": BENCHMARK_REASONING_EFFORT},
    )
    log_file = target.logs / f"llama-benchmark-{build_name or 'active'}-{profile_name}.log"
    baseline = snapshot_dict()
    results: dict[str, list[Sample]] = {}
    prefill: dict[str, Sample] = {}
    warmup_seconds = {}
    resident = {}
    startup_started = time.perf_counter()
    with running_server(config, log_file, title="Model benchmark", ready_timeout=startup_timeout, wait=False) as (
        base_url,
        command,
        process,
    ):
        monitor = GpuMemoryMonitor(process.pid, target.logs / f"vram-{build_name or 'active'}-{profile_name}.jsonl")
        monitor.stage = "startup"
        resource_stop, resource_samples, resource_thread = start_process_resources(
            process, process.pid, lambda: monitor.stage
        )
        try:
            with monitor:
                await_http(base_url, process, startup_timeout)
                startup_seconds = time.perf_counter() - startup_started
                lifecycle = BenchmarkLifecycle(
                    lambda: f"{process.pid}:{profile_name}" if process.poll() is None else ""
                )
                lifecycle.adopt_prepared(startup_seconds)
                filler = _build_filler(ctx_fill)
                for label, prompt in prompts.items():
                    full_prompt = filler + prompt
                    monitor.stage = f"warmup-{label}"
                    warmup_started = time.perf_counter()
                    lifecycle.warmup(
                        lambda full_prompt=full_prompt: _completion_request(
                            base_url, full_prompt, warmup_tokens, request_timeout, False
                        )
                    )
                    monitor.stage = f"prefill-{label}"
                    prefill[label] = _completion_request(base_url, full_prompt, warmup_tokens, request_timeout, False)
                    warmup_seconds[label] = time.perf_counter() - warmup_started
                    monitor.stage = f"resident-{label}"
                    resident[label] = snapshot_dict(process.pid)
                    results[label] = []
                    for index in range(repeats):
                        monitor.stage = f"request-{label}-{index + 1}"
                        sample, _ = lifecycle.measure(
                            lambda full_prompt=full_prompt: _completion_request(
                                base_url, full_prompt, max_tokens, request_timeout, True
                            )
                        )
                        results[label].append(sample)
        finally:
            stop_resource_watcher(resource_stop, resource_thread)
    resources = summarize_resources(resource_samples)
    resource_name = f"resources-{build_name or 'active'}-{profile_name}.json"
    (target.logs / resource_name).write_text(json.dumps(resource_samples, indent=2) + "\n", encoding="utf-8")
    metrics = {
        "benchmark": lifecycle.record(),
        **monitor.summary(),
        "baseline": baseline,
        "resident": resident,
        "startup_seconds": startup_seconds,
        "warmup_seconds": warmup_seconds,
        "command": command,
        "trace": str(monitor.log_path),
        "execution_context": context,
        "resources": resources,
        "request_samples": {name: [asdict(sample) for sample in samples] for name, samples in results.items()},
        "prefill_samples": {name: asdict(sample) for name, sample in prefill.items()},
        "limitations": "Sampled dedicated-memory counters; peaks may be missed. Per-process allocations can exceed adapter "
        "physical usage. Counter polling may affect CPU load.",
    }
    (target.artifacts / f"metrics-{build_name or 'active'}-{profile_name}.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8"
    )
    return ProfileRun(results, prefill, metrics)


def _profile_meta(profile_name: str, build_name: str | None) -> dict[str, str]:
    """Resolve a profile's model/ini/params for the CSV record."""
    profile = ALL_LLAMACPP_PROFILES[profile_name]
    params = "; ".join(f"{k}={v}" for k, v in sorted(profile.extra_args.items()))
    return {
        "build": build_name or base_cfg.llamacpp_build("coding"),
        "profile": profile_name,
        "model": profile.model,
        "ini": profile.ini,
        "params": params,
    }


def _summarize(samples: list[Sample]) -> str:
    values = [s.tokens_per_second for s in samples]
    mean = statistics.mean(values)
    if len(values) > 1:
        spread = statistics.stdev(values)
        return f"{mean:.1f} +/- {spread:.1f}"
    return f"{mean:.1f}"


def _overthink_profile(
    profile_name: str,
    prompts: dict[str, str],
    startup_timeout: float,
    request_timeout: float,
    build_name: str | None = None,
    *,
    paths: RunPaths | None = None,
    seams: RunSeams | None = None,
    post: JsonPost | None = None,
) -> dict[str, dict[str, Any]]:
    """One chat request per prompt.

    Reports how much of the generation went to thinking vs the visible answer.

    - Uses /v1/chat/completions so the template actually renders (reasoning
      effort / thinking defaults apply)
    - reasoning-format=auto (set in the ini) splits thoughts into
      message.reasoning_content. Char counts stand in for token counts
    - No max_tokens cap, so runaways get unlimited room
    - Single request, no repeats, no ignore_eos: this is a behavior probe,
      not a speed benchmark
    Write all transcripts as a single JSON file
    """
    target = output if paths is None else paths
    send = post_json if post is None else post
    config = LlamaConfig(
        profile_name,
        build_name=build_name,
        profiles=ALL_LLAMACPP_PROFILES,
        ini_overrides={"reasoning-effort": BENCHMARK_REASONING_EFFORT},
    )
    log_file = target.logs / f"llama-overthink-{build_name or 'active'}-{profile_name}.log"
    results: dict[str, dict[str, Any]] = {}
    with running_server(config, log_file, title="Model behavior probe", ready_timeout=startup_timeout, seams=seams) as (
        base_url,
        _command,
        _process,
    ):
        for label, prompt in prompts.items():
            wall_start = time.perf_counter()
            response = send(
                f"{base_url}/v1/chat/completions",
                {"messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "stream": False},
                request_timeout,
            )
            wall_elapsed = time.perf_counter() - wall_start

            message = (response.get("choices") or [{}])[0].get("message", {})
            thinking = str(message.get("reasoning_content") or "")
            answer = str(message.get("content") or "")
            timings = response.get("timings") or {}
            tokens = int(timings.get("predicted_n") or response.get("usage", {}).get("completion_tokens") or 0)
            seconds = float(timings.get("predicted_ms") or 0) / 1000.0 or wall_elapsed
            results[label] = {
                "tokens": tokens,
                "tokens_per_second": tokens / seconds if seconds > 0 else 0.0,
                "wall_seconds": wall_elapsed,
                "think_chars": len(thinking),
                "answer_chars": len(answer),
                "answer": answer.strip(),
            }

            results[label]["thinking"] = thinking
            results[label]["prompt"] = prompt

        transcript_path = (
            target.artifacts / "overthink" / f"{build_name or base_cfg.llamacpp_build('coding')}-{profile_name}.json"
        )
        transcript_path.parent.mkdir(parents=True, exist_ok=True)
        transcript_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    return results


def _overthink_line(run_label: str, label: str, row: dict[str, Any]) -> str:
    """~8k thinking tokens at ~3 chars/token."""
    total_chars = row["think_chars"] + row["answer_chars"]
    share = f"{row['think_chars'] / total_chars:.0%}" if total_chars else "-"
    runaway = " RUNAWAY" if row["think_chars"] >= 24000 else ""
    return (
        f"{run_label}\t{label}\t{row['tokens']}{runaway}\t{row['tokens_per_second']:.1f}\t"
        f"{row['wall_seconds']:.1f}\t{row['think_chars']}\t{row['answer_chars']}\t{share}\t{row['answer'][:60]}"
    )


def _run_overthink(
    args: argparse.Namespace,
    builds: list[str | None],
    prompts: dict[str, str],
    summary_lines: list[str],
    *,
    paths: RunPaths | None = None,
) -> bool:
    summary_lines.append("build/profile\tprompt\ttokens\ttok/s\twall_s\tthink_chars\tanswer_chars\tthink_share\tanswer")
    print(summary_lines[-1])
    failed = False
    for build_name in builds:
        for profile_name in args.profiles:
            run_label = f"{build_name or base_cfg.llamacpp_build('coding')}/{profile_name}"
            print(f"[INFO] {run_label}\t-\tstarting", flush=True)
            try:
                results = _overthink_profile(
                    profile_name, prompts, args.startup_timeout, args.request_timeout, build_name, paths=paths
                )
                for label, row in results.items():
                    line = _overthink_line(run_label, label, row)
                    summary_lines.append(line)
                    print(line, flush=True)
            except Exception as error:
                failed = True
                line = f"{run_label}\tERROR\t{error}"
                summary_lines.append(line)
                print(line, flush=True)
    return failed


def _prefill_fields(cold: Sample) -> tuple[str, str]:
    if cold.prompt_tokens < MIN_PREFILL_TOKENS or cold.prompt_seconds <= 0:
        return "-", ""
    return f"{cold.prompt_tokens_per_second:.1f}", f"{cold.prompt_seconds:.2f}"


def _decode_profile(
    build_name: str | None,
    run_label: str,
    profile_name: str,
    results: dict[str, list[Sample]],
    prefill: dict[str, Sample],
    memory: dict[str, Any],
    summary_lines: list[str],
) -> list[dict[str, str]]:
    meta = _profile_meta(profile_name, build_name)
    resident_values = [
        s["process_used_mb"] for s in memory["resident"].values() if s and s["process_used_mb"] is not None
    ]
    meta.update(
        {
            "vram_resident_process_mib": str(max(resident_values)) if resident_values else "",
            "vram_peak_process_mib": str(memory["peak_process_used_mb"])
            if memory["peak_process_used_mb"] is not None
            else "",
        }
    )
    csv_rows: list[dict[str, str]] = []
    all_samples: list[Sample] = []
    for label, samples in results.items():
        all_samples.extend(samples)
        cold = prefill[label]
        prefill_rate, prefill_seconds = _prefill_fields(cold)
        avg_seconds = statistics.mean(s.seconds for s in samples)
        line = f"{run_label}\t{label}\t{samples[0].tokens}\t{cold.prompt_tokens}\t{prefill_rate}\t{_summarize(samples)}"
        summary_lines.append(line)
        print(line, flush=True)
        csv_rows.append(
            {
                **meta,
                "prompt": label,
                "tokens": str(samples[0].tokens),
                "ctx_depth": str(cold.prompt_tokens),
                "prefill_tok_s": "" if prefill_rate == "-" else prefill_rate,
                "prefill_s": prefill_seconds,
                "decode_avg_s": f"{avg_seconds:.1f}",
                "decode_tok_s": _summarize(samples),
                "cached_tokens": str(statistics.median(s.cached_tokens for s in samples)),
            }
        )
    if len(results) > 1:
        avg_seconds = statistics.mean(s.seconds for s in all_samples)
        cold_tokens = sum(prefill[label].prompt_tokens for label in results)
        cold_seconds = sum(prefill[label].prompt_seconds for label in results)
        measured = all(_prefill_fields(prefill[label])[0] != "-" for label in results)
        rate = f"{cold_tokens / cold_seconds:.1f}" if measured and cold_seconds else "-"
        line = f"{run_label}\toverall\t{all_samples[0].tokens}\t{cold_tokens}\t{rate}\t{_summarize(all_samples)}"
        summary_lines.append(line)
        print(line, flush=True)
        csv_rows.append(
            {
                **meta,
                "prompt": "overall",
                "tokens": str(all_samples[0].tokens),
                "ctx_depth": str(cold_tokens),
                "prefill_tok_s": "" if rate == "-" else rate,
                "prefill_s": f"{cold_seconds:.2f}" if rate != "-" else "",
                "decode_avg_s": f"{avg_seconds:.1f}",
                "decode_tok_s": _summarize(all_samples),
                "cached_tokens": str(statistics.median(s.cached_tokens for s in all_samples)),
            }
        )
    return csv_rows


def _run_decode(
    args: argparse.Namespace,
    builds: list[str | None],
    prompts: dict[str, str],
    summary_lines: list[str],
    *,
    profile_runner: Callable[..., ProfileRun] | None = None,
    paths: RunPaths | None = None,
) -> tuple[bool, list[dict[str, str]]]:
    runner = _run_profile if profile_runner is None else profile_runner
    summary_lines.append("build/profile\tprompt\ttokens\tctx_depth\tprefill_tok/s\tdecode_tok/s")
    print(summary_lines[-1])
    failed = False
    csv_rows: list[dict[str, str]] = []
    for build_name in builds:
        for profile_name in args.profiles:
            run_label = f"{build_name or base_cfg.llamacpp_build('coding')}/{profile_name}"
            print(f"[INFO] {run_label}\t-\tstarting", flush=True)
            try:
                results, prefill, memory = runner(
                    profile_name,
                    prompts,
                    args.max_tokens,
                    args.warmup_tokens,
                    args.repeats,
                    args.startup_timeout,
                    args.request_timeout,
                    build_name,
                    args.ctx_fill,
                    paths=paths,
                )
                csv_rows += _decode_profile(
                    build_name, run_label, profile_name, results, prefill, memory, summary_lines
                )
            except Exception as error:
                failed = True
                line = f"{run_label}\tERROR\t{error}"
                summary_lines.append(line)
                print(line, flush=True)
    return failed, csv_rows


def _write_summary(output: RunPaths, summary_lines: list[str], name: str) -> Path:
    summary_lines.append("")
    summary_lines.append(f"Benchmark finished: {datetime.now().isoformat(timespec='seconds')}")
    summary_file = output.artifacts / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.txt"
    summary_file.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
    print(f"[INFO] Summary written to: {summary_file}")
    return summary_file


def _write_csv(output: RunPaths, csv_rows: list[dict[str, str]]) -> None:
    csv_file = output.artifacts / f"llama-benchmark-csv-{datetime.now():%Y%m%d-%H%M%S}.csv"
    fieldnames = [
        "timestamp",
        "build",
        "profile",
        "model",
        "ini",
        "params",
        "prompt",
        "tokens",
        "ctx_depth",
        "prefill_tok_s",
        "prefill_s",
        "decode_avg_s",
        "decode_tok_s",
        "cached_tokens",
        "vram_resident_process_mib",
        "vram_peak_process_mib",
        "vram_peak_adapter_mib",
    ]
    stamp = datetime.now().isoformat(timespec="seconds")
    with csv_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in csv_rows:
            writer.writerow({**row, "timestamp": stamp})
    print(f"[INFO] CSV written to: {csv_file}")


def main(argv: list[str] | None = None, *, seams: ProfileSeams | None = None) -> None:
    """None means "whatever ACTIVE_LLAMACPP_BUILD points at"."""
    active = ProfileSeams() if seams is None else seams
    parser = argparse.ArgumentParser(description="Benchmark configured llama.cpp profiles")
    parser.add_argument(
        "--profiles",
        nargs="+",
        choices=sorted(ALL_LLAMACPP_PROFILES),
        default=["qwen4"],
        help="Profiles to benchmark (default: Qwen4).",
    )
    parser.add_argument(
        "--builds",
        nargs="+",
        choices=sorted(base_cfg.LLAMACPP_BUILDS),
        default=None,
        help="llama.cpp builds to benchmark. Default: the active build. Runs the cross product with --profiles.",
    )
    parser.add_argument(
        "--prompt-set",
        nargs="+",
        choices=sorted(DEFAULT_PROMPTS),
        default=sorted(DEFAULT_PROMPTS),
        help="Which built-in prompts to test (default: all).",
    )
    parser.add_argument("--max-tokens", type=int, default=128, help="Tokens generated per timed request.")
    parser.add_argument("--warmup-tokens", type=int, default=32, help="Tokens generated by the untimed warmup request.")
    parser.add_argument("--repeats", type=int, default=3, help="Timed requests per prompt (more = less noisy, slower).")
    parser.add_argument(
        "--ctx-fill",
        type=int,
        default=0,
        help="Filler tokens prepended to every prompt (0 = off). Test long-context effects like adaptive MTP.",
    )
    parser.add_argument("--startup-timeout", type=float, default=180)
    parser.add_argument("--request-timeout", type=float, default=300)
    parser.add_argument(
        "--overthink",
        action="store_true",
        help="Behavior probe instead of a speed benchmark. Sends one reasoning-bait chat "
        "request per profile and reports thinking share.",
    )
    args = parser.parse_args(argv)
    context = require_native_execution("llama.cpp benchmark")
    print(f"[OK] Execution context: {json.dumps(context)}", flush=True)
    check_running = launch_util.llama_server_running if active.llama_running is None else active.llama_running
    if check_running():
        raise RuntimeError("Stop the existing llama-server before running profile benchmarks")
    target = BenchmarkPaths(__file__).new_run() if active.output is None else active.output
    with report_run(
        target,
        "llamacpp/benchmark_llamacpp_profiles",
        "model-comparison",
        reasoning=BENCHMARK_REASONING_EFFORT if args.overthink else "not applicable (raw completion)",
    ):
        builds: list[str | None] = args.builds or [None]

        if args.overthink:
            prompts = {label: OVERTHINK_PROMPTS[label] for label in OVERTHINK_PROMPTS}
        else:
            prompts = {label: DEFAULT_PROMPTS[label] for label in args.prompt_set}
        target.logs.mkdir(parents=True, exist_ok=True)
        target.artifacts.mkdir(parents=True, exist_ok=True)
        summary_lines = [
            f"Benchmark started: {datetime.now().isoformat(timespec='seconds')}",
            f"Mode: {'overthink probe' if args.overthink else 'decode speed'}",
            f"Builds: {', '.join(b or base_cfg.llamacpp_build('coding') for b in builds)}",
            f"Profiles: {', '.join(args.profiles)}",
            f"Prompts: {', '.join(prompts)}",
            f"Max tokens: {args.max_tokens}; warmup tokens: {args.warmup_tokens}; repeats: {args.repeats}",
            f"Context fill: {'~' + str(args.ctx_fill) + ' tokens' if args.ctx_fill else 'off'}",
            "",
        ]

        if args.overthink:
            failed = _run_overthink(args, builds, prompts, summary_lines, paths=target)
            summary_file = _write_summary(target, summary_lines, "llama-overthink-summary")
            if failed:
                raise RuntimeError(f"Profile benchmark failed; see {summary_file}")
            return

        failed, csv_rows = _run_decode(
            args, builds, prompts, summary_lines, paths=target, profile_runner=active.run_profile
        )
        summary_file = _write_summary(target, summary_lines, "llama-benchmark-summary")
        if csv_rows:
            _write_csv(target, csv_rows)
        if failed:
            raise RuntimeError(f"Profile benchmark failed; see {summary_file}")


if __name__ == "__main__":
    consent.require(BENCHMARK_SECONDS)
    with timed("llamacpp/benchmark_llamacpp_profiles"):
        main()
