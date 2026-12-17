"""Repeated paired speculation comparisons using llama.cpp's SPEED-Bench client."""

import argparse
import json
import math
import os
import runpy
import statistics
import time
from collections.abc import Callable, MutableMapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from scipy.stats import t

from scripts.benchmarks.llamacpp.benchmark_ngram import CANDIDATES, Candidate
from scripts.benchmarks.llamacpp.trial import (
    JsonPost,
    RunSeams,
    post_json,
    require_free_session,
    running_server,
    speculation_config,
)
from scripts.benchmarks.shared import reporting
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS, BenchmarkLifecycle
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import BENCHMARK_REASONING_EFFORT, report_run
from scripts.config import project_config as project_cfg
from scripts.launchers.llamacpp.llamacpp import LlamaConfig
from scripts.shared import consent as consent_gate
from scripts.shared.alternation import measured_order
from scripts.shared.timing import timed


@dataclass(frozen=True)
class MainSeams:
    argv: Sequence[str] | None = None
    bench_loader: Callable[[str], dict[str, Any]] | None = None
    config: Callable[[], Any] | None = None
    paths: Callable[[str], Any] | None = None
    post: JsonPost | None = None
    environ: MutableMapping[str, str] | None = None
    free_session: Callable[[], None] | None = None
    server: RunSeams | None = None


def _run_candidate(
    conf: LlamaConfig,
    output: RunPaths,
    bench: dict[str, Any],
    samples: list[Any],
    inputs: dict[str, Any],
    candidate: Candidate,
    round_index: int,
    rounds: int,
    *,
    post: JsonPost | None = None,
    seams: RunSeams | None = None,
) -> dict[str, Any]:
    print(f"[RUN] round {round_index + 1}/{rounds}: {candidate.name}", flush=True)
    send = post_json if post is None else post
    trial_started = time.perf_counter()
    options = candidate.options()
    trial = speculation_config(conf, options)
    log = output.logs / f"{round_index}-{candidate.name}.log"
    setup_started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    with running_server(trial, log, title="SPEED-Bench speculation", seams=seams) as (base, command, process):
        lifecycle = BenchmarkLifecycle(lambda: f"{process.pid}:{candidate.name}" if process.poll() is None else "")
        lifecycle.adopt_prepared(time.perf_counter() - setup_started)
        lifecycle.warmup(
            lambda: send(
                f"{base}/completion",
                {"prompt": "Describe a red bicycle.", "n_predict": 32, "temperature": 0, "cache_prompt": False},
                120,
            )
        )
        for sample in samples:
            result, timing = lifecycle.measure(
                lambda sample=sample: bench["run_one"](
                    sample, f"{base}/v1/chat/completions", trial.alias, 256, inputs, 120
                ),
                accept=lambda value: value.ok,
            )
            rows.append({**asdict(result), **timing})
            (output.artifacts / f"{round_index}-{candidate.name}.json").write_text(
                json.dumps({"command": command, "options": options, "results": rows}, indent=2), encoding="utf-8"
            )
            if not result.ok:
                raise RuntimeError(result.error)
            print(
                f"[RESULT] {sample.category}: {result.predicted_per_second:.2f} tok/s, "
                f"{result.latency_s:.2f}s, input={result.prompt_tokens}",
                flush=True,
            )
    return {
        "results": rows,
        "benchmark": lifecycle.record(),
        "whole_trial_seconds": time.perf_counter() - trial_started,
    }


def _build_evidence(
    args: argparse.Namespace,
    samples: list[Any],
    inputs: dict[str, Any],
    conf: LlamaConfig,
    selected: tuple[Candidate, ...],
    baseline: str,
) -> dict[str, Any]:
    return {
        "rounds": [],
        "samples": [asdict(sample) for sample in samples],
        "extra_inputs": inputs,
        "output_cap": 256,
        "model": str(conf.model),
        "build": str(conf.build_dir),
        "scope": "English/code short-input speed; no answer-quality grading",
        "target_seconds": args.seconds,
        "candidates": {candidate.name: candidate.options() for candidate in selected},
        "baseline": baseline,
    }


def _compare(evidence: dict[str, Any], selected: tuple[Candidate, ...], baseline: str) -> dict[str, Any]:

    comparisons = {}
    for candidate in selected:
        if candidate.name == baseline:
            continue
        ratios = [
            math.log(
                sum(row["latency_s"] for row in pair[baseline]["results"])
                / sum(row["latency_s"] for row in pair[candidate.name]["results"])
            )
            for pair in evidence["rounds"]
        ]
        mean = statistics.mean(ratios)
        interval = None
        if len(ratios) > 1:
            margin = float(t.ppf(0.975, len(ratios) - 1)) * statistics.stdev(ratios) / math.sqrt(len(ratios))
            interval = [100 * (1 - math.exp(-bound)) for bound in (mean - margin, mean + margin)]
        comparisons[candidate.name] = {
            "request_time_reduction_percent": 100 * (1 - math.exp(-mean)),
            "round_time_reduction_percent": [100 * (1 - math.exp(-value)) for value in ratios],
            "approximate_95_percent_interval": interval,
        }
    return {
        "baseline": baseline,
        "candidates": comparisons,
        "interval_method": "paired round-level log latency ratios, Student t; small-sample normality assumption",
        "defaults_changed": False,
    }


def main(seams: MainSeams | None = None) -> None:
    active = MainSeams() if seams is None else seams
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mtp-depths", nargs="+", type=int)
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--seconds", type=float, default=600)
    args = parser.parse_args(active.argv)
    selected = (
        tuple(Candidate(f"mtp-{depth}", mtp=depth, minimum=48) for depth in args.mtp_depths)
        if args.mtp_depths
        else CANDIDATES[:2]
    )
    baseline = selected[0].name if args.mtp_depths else "legacy"
    check_free = require_free_session if active.free_session is None else active.free_session
    check_free()
    cache = project_cfg.CACHE_DIR / "hf-benchmarks"
    environ = os.environ if active.environ is None else active.environ
    environ.update(HF_HOME=str(cache), HF_HUB_CACHE=str(cache / "hub"), HF_DATASETS_CACHE=str(cache / "datasets"))
    loader = runpy.run_path if active.bench_loader is None else active.bench_loader
    bench = loader(str(project_cfg.BENCHMARK_TOOLS_DIR / "speed-bench/speed_bench.py"))
    samples = bench["load_samples"](argparse.Namespace(bench="qualitative", category="coding,writing", limit=2))
    paths = BenchmarkPaths if active.paths is None else active.paths
    output = paths(__file__).new_run()
    config = LlamaConfig if active.config is None else active.config
    conf = config()
    inputs = {
        "temperature": 0,
        "seed": 42,
        "cache_prompt": False,
        "ignore_eos": True,
        "reasoning_effort": BENCHMARK_REASONING_EFFORT,
    }
    evidence = _build_evidence(args, samples, inputs, conf, selected, baseline)
    with report_run(
        output, "llamacpp/benchmark_speedbench", "low-context", reasoning=str(inputs["reasoning_effort"])
    ) as report:
        print(f"[OUTPUT] {output.root}", flush=True)
        started = time.perf_counter()
        previous_pair_seconds = 0.0
        for round_index in range(args.repeats):
            if round_index and time.perf_counter() - started + previous_pair_seconds > args.seconds:
                break
            pair_started = time.perf_counter()
            pair = {}
            for candidate in measured_order(selected, round_index):
                pair[candidate.name] = _run_candidate(
                    conf,
                    output,
                    bench,
                    samples,
                    inputs,
                    candidate,
                    round_index,
                    args.repeats,
                    post=active.post,
                    seams=active.server,
                )
            evidence["rounds"].append(pair)
            (output.artifacts / "results.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            previous_pair_seconds = time.perf_counter() - pair_started
        evidence["comparison"] = _compare(evidence, selected, baseline)
        (output.artifacts / "results.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        print(f"[COMPARISON] {evidence['comparison']}", flush=True)
        reporting.record_inputs(report, frameworks=("llamacpp",), models={"chat": conf.model})


if __name__ == "__main__":
    consent_gate.require(BENCHMARK_SECONDS)
    with timed("llamacpp/benchmark_speedbench"):
        main()
