"""Issue #3695 harness: warm decode, cold prompt read and cache reuse for a Strata config or endpoint."""

import argparse
import json
import secrets
import statistics
import subprocess
import time
from pathlib import Path
from typing import Any

from scripts.benchmarks.coding_agent.shared.benchmark_requests import chat_body, stream_chat
from scripts.benchmarks.shared import preflight as preflight_check
from scripts.benchmarks.shared import rerun
from scripts.benchmarks.shared import strata as strata_benchmark
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS, BenchmarkLifecycle
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.strata import connections
from scripts.launchers import launch_util
from scripts.launchers.strata import strata_pi
from scripts.shared import consent
from scripts.shared.execution_context import require_native_execution
from scripts.shared.wait import wait_ready

WARMUP_PROMPT = "Describe a red ball in one sentence."
COLD_TAIL = "Explain Python lists versus tuples in at least 300 words."


def _cold_prompt(approx_tokens: int) -> str:
    """Deterministic filler close to the issue's 31.6K-token cold prompt."""
    parts: list[str] = []
    index = 0
    while len("".join(parts)) < approx_tokens * 3.6:
        parts.append(
            f"def example_{index}(values):\n"
            f"    return [value + {index} for value in values if value % 7 == {index % 7}]\n"
        )
        index += 1
    return "".join(parts) + "\n" + COLD_TAIL


class ReferenceConnection:
    def __init__(self, config: dict[str, Any], base_url: str, api_key: str) -> None:
        self._config = config
        self._base_url = base_url
        self._api_key = api_key

    @property
    def config(self) -> dict[str, Any]:
        return self._config

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def api_key(self) -> str:
        return self._api_key


def _request(connection: ReferenceConnection, messages: list[dict[str, str]], tokens: int) -> dict[str, Any]:
    body = chat_body(connection.config["model_name"], messages, tokens)
    return stream_chat(connection, body, timeout=900)


def _prepare(source: connections.StrataConnection, arm: RunPaths) -> connections.StrataConnection:
    secret = secrets.token_hex(32)
    data = strata_benchmark.runtime_config(source, arm.logs / "engine.log", api_key=secret, reasoning_off=True)
    path = arm.temp / "server.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return connections.StrataConnection(path, data, coding_clients.STRATA_SERVICE.port, secret)


def _run_arm(
    label: str,
    source: connections.StrataConnection | None,
    arm: RunPaths,
    args: argparse.Namespace,
    *,
    endpoint: ReferenceConnection | None = None,
) -> dict[str, Any]:
    """the driver frees the previous engine's VRAM asynchronously. Starting at once loses the expert cache.

    the issue discards its first 200-token run:
    cold expert pages dominate it
    """
    process: subprocess.Popen[Any] | None = None
    process_started: float | None = None
    strata_connection: connections.StrataConnection | None = None
    if endpoint is None:
        if source is None:
            raise ValueError("a Strata arm needs --strata-config")
        launch_util.kill_processes_on_ports(coding_clients.STRATA_SERVICE.port)
        time.sleep(8)
        strata_connection = _prepare(source, arm)
        connection = ReferenceConnection(
            strata_connection.config, strata_connection.base_url, strata_connection.api_key
        )
        result: dict[str, Any] = {"label": label, "source": str(source.config_path), "status": "running"}
        started = time.perf_counter()
        process = strata_pi.start_backend(strata_connection, arm.logs / "server.log")
        process_started = launch_util.process_start_time(process.pid)
    else:
        connection = endpoint
        result = {"label": label, "source": endpoint.base_url, "status": "running"}
        started = time.perf_counter()
    try:
        if process is not None:
            if strata_connection is None:
                raise RuntimeError("Strata backend was started without a connection")
            wait_ready(
                lambda: strata_pi.ready_model(strata_connection) is not None,
                args.startup_timeout,
                label=f"Strata {label}",
                process=process,
                interval=1,
            )
            result["startup_seconds"] = time.perf_counter() - started
            lifecycle = BenchmarkLifecycle(lambda: f"{process.pid}:{label}" if process.poll() is None else "")
            lifecycle.adopt_prepared(result["startup_seconds"])
        else:
            result["startup_seconds"] = None
            lifecycle = BenchmarkLifecycle(lambda: label)
            lifecycle.adopt_prepared(0.0, acquisition=True)

        lifecycle.warmup(lambda: _request(connection, [{"role": "user", "content": WARMUP_PROMPT}], args.decode_tokens))
        samples = []
        for index in range(args.repeats):
            row, timing = lifecycle.measure(
                lambda: _request(connection, [{"role": "user", "content": WARMUP_PROMPT}], args.decode_tokens)
            )
            row.update(timing)
            samples.append(row)
            speed = (row.get("accounting") or {}).get("decode_tokens_per_second")
            print(f"  [INFO] decode {index + 1}/{args.repeats}: {speed:.2f} tok/s", flush=True)
        rates = []
        for row in samples:
            rate = (row.get("accounting") or {}).get("decode_tokens_per_second")
            if rate:
                rates.append(rate)
        result["decode"] = {
            "median": statistics.median(rates) if rates else None,
            "min": min(rates) if rates else None,
            "max": max(rates) if rates else None,
            "samples": rates,
        }

        prompt = _cold_prompt(args.cold_tokens)
        cold = _request(connection, [{"role": "user", "content": prompt}], args.cold_output_tokens)
        accounting = cold.get("accounting") or {}
        result["cold_prompt"] = {
            "prompt_tokens": accounting.get("prompt_tokens"),
            "prefill_tokens_per_second": accounting.get("prefill_tokens_per_second"),
            "ttft_seconds": accounting.get("ttft_seconds"),
        }
        print(
            f"  [INFO] cold prompt: {accounting.get('prompt_tokens')} tokens at "
            f"{accounting.get('prefill_tokens_per_second')} tok/s",
            flush=True,
        )

        history = [
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": cold["content"] or "ok"},
            {"role": "user", "content": "Repeat the last thing you said in one short sentence."},
        ]
        reuse = _request(connection, history, args.cold_output_tokens)
        reused = reuse.get("accounting") or {}
        total = reused.get("prompt_tokens") or 0
        prefilled = reused.get("prefilled_tokens") or 0
        result["reuse"] = {
            "prompt_tokens": total,
            "prefilled_tokens": prefilled,
            "reuse_percent": round(100 * (total - prefilled) / total, 1) if total else None,
        }
        result["status"] = "completed"
        print(f"  [INFO] prompt reuse: {result['reuse']['reuse_percent']}% of {total} tokens", flush=True)
    finally:
        result["total_seconds"] = time.perf_counter() - started
        if process is not None:
            if process.poll() is None:
                launch_util.kill_process_tree(process.pid)
            launch_util.sweep_escaped_children(coding_clients.STRATA_SERVICE.port, process_started)
            process.wait(timeout=20)
        (arm.artifacts / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strata-config", type=Path, action="append", default=[])
    parser.add_argument(
        "--endpoint", help="OpenAI-compatible base URL. measure this endpoint instead of a Strata config"
    )
    parser.add_argument("--api-key", default="", help="Bearer token for --endpoint")
    parser.add_argument("--model", default="", help="Model name for --endpoint")
    parser.add_argument("--label", default="endpoint", help="Arm label for --endpoint")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--decode-tokens", type=int, default=200)
    parser.add_argument("--cold-tokens", type=int, default=32000)
    parser.add_argument("--cold-output-tokens", type=int, default=32)
    parser.add_argument("--startup-timeout", type=float, default=300)
    parser.add_argument("--rerun", action="store_true", help="Repeat an identical recorded arm")
    args = parser.parse_args()
    endpoint_mode = bool(args.endpoint)
    configs = args.strata_config or [coding_clients.STRATA_SERVICE.config_path]
    measurement = {
        "engine": "endpoint" if endpoint_mode else "strata",
        "configs": [] if endpoint_mode else [str(path) for path in configs],
        "endpoint": args.endpoint or "",
        "model": (args.model or "qwen4-35b-a3b-ud-iq4_xs") if endpoint_mode else "",
        "label": args.label if endpoint_mode else "",
        "repeats": args.repeats,
        "decode_tokens": args.decode_tokens,
        "cold_tokens": args.cold_tokens,
        "cold_output_tokens": args.cold_output_tokens,
    }
    rerun.check("benchmark_strata_reference", measurement, rerun=args.rerun)
    context = {} if endpoint_mode else require_native_execution("Strata reference benchmark")
    output = BenchmarkPaths(__file__).new_run()
    print(f"[OUTPUT] {output.root}", flush=True)
    results = []
    if endpoint_mode:
        base = args.endpoint.rstrip("/")
        if not base.endswith("/v1"):
            base += "/v1"
        connection = ReferenceConnection({"model_name": args.model or "qwen4-35b-a3b-ud-iq4_xs"}, base, args.api_key)
        arm = RunPaths(output.root / "arm-0")
        arm.create()
        print(f"[ARM] {args.label}", flush=True)
        results.append(_run_arm(args.label, None, arm, args, endpoint=connection))
    else:
        inputs = {str(path): path for path in configs}
        preflight_check.require_paths(inputs)
        preflight_check.require_free_ports({"strata": coding_clients.STRATA_SERVICE.port})
        preflight_check.announce("strata reference harness")
        for index, path in enumerate(configs):
            arm = RunPaths(output.root / f"arm-{index}")
            arm.create()
            source = connections.saved_connections(path)[0]
            print(f"[ARM] {path.name}", flush=True)
            results.append(_run_arm(path.name, source, arm, args))
    rerun.record("benchmark_strata_reference", measurement)
    (output.root / "artifacts").mkdir(parents=True, exist_ok=True)
    (output.root / "artifacts" / "summary.json").write_text(
        json.dumps({"execution_context": context, "results": results}, indent=2) + "\n", encoding="utf-8"
    )
    print("\n=== REFERENCE HARNESS ===")
    for result in results:
        decode = result.get("decode") or {}
        cold = result.get("cold_prompt") or {}
        reuse = result.get("reuse") or {}
        print(
            f"[INFO] - {result['label']}: decode {decode.get('median')} tok/s, "
            f"prompt {cold.get('prefill_tokens_per_second')} tok/s, "
            f"reuse {reuse.get('reuse_percent')}%"
        )


if __name__ == "__main__":
    consent.require(BENCHMARK_SECONDS)
    main()
