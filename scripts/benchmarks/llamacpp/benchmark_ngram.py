"""Compare speculation on fresh short generation and token-sized source rewriting.

Three candidates remain: the shipped profile, the legacy settings and the no-ngram anchor, which
  is what a regression would show up in. Dropped after measurement rather than re-run each sweep:
  amd-deep12 (2x slower generation, no rewrite gain), dense-short (lost on rewrite), amd-min24 (the
  bare defaults) and amd-mtp1 (faster, rejected for its accuracy trade, not a speed question).
"""

import argparse
import ast
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.benchmarks.llamacpp.trial import JsonPost, require_free_session, running_server, speculation_config
from scripts.benchmarks.llamacpp.trial import post_json as json_post
from scripts.benchmarks.shared import reporting
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS, BenchmarkLifecycle
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.reporting import context_category, report_run
from scripts.config import project_config as project_cfg
from scripts.config.llamacpp.profiles import ALL_LLAMACPP_PROFILES
from scripts.launchers.llamacpp.llamacpp import LlamaConfig
from scripts.shared import consent
from scripts.shared.alternation import measured_order
from scripts.shared.timing import timed


@dataclass(frozen=True)
class Candidate:
    """the confidence gate: drafting stops once the head is this unsure. 0 means ungated."""

    name: str
    speculation: str = "draft-mtp,ngram-mod"
    mtp: int = 2
    lookup: int = 24
    minimum: int = 24
    maximum: int = 64
    p_min: float = 0.0

    def options(self) -> dict[str, str]:
        options = {
            "spec-type": self.speculation,
            "spec-draft-n-max": str(self.mtp),
            "spec-ngram-mod-n-match": str(self.lookup),
            "spec-ngram-mod-n-min": str(self.minimum),
            "spec-ngram-mod-n-max": str(self.maximum),
        }
        if self.p_min:
            options["spec-draft-p-min"] = f"{self.p_min:g}"
        return options


CANDIDATES = (
    Candidate("current", minimum=48),
    Candidate("legacy", lookup=32, minimum=4, maximum=8),
    Candidate("mtp-only", speculation="draft-mtp"),
)


@dataclass(frozen=True)
class Settings:
    rounds: int = 1
    context_tokens: int = 1024
    output_tokens: int = 128
    timeout: float = 600


def _source_block(index: int) -> str:
    return (
        f"def normalize_record_{index}(record):\n"
        f"    identifier = str(record.get('id_{index}', '')).strip()\n"
        f"    amount = int(record.get('amount_{index}', {index + 1}))\n"
        "    if amount < 0:\n        raise ValueError('negative amount')\n"
        f"    return {{'identifier': identifier, 'amount': amount, 'group': {index % 17}}}\n\n"
    )


@dataclass(frozen=True)
class Workload:
    """a rewrite reproduces a function, so it needs room the shared output budget does not give.

    stop sequences for the raw completion. A rewrite stops at the next reference file header so
      a correct function is not failed for spilling into the file dump that follows it
    """

    kind: str
    prompt: str
    requested_depth: int = 0
    expected: str | None = None
    output_tokens: int = 0
    stop: tuple[str, ...] = ()


CODE_START = re.compile(r"^(?:def |class |@)")


def _first_parsable_block(content: str) -> str | None:
    """The code the model wrote, without an echoed instruction above it or prose after it.

    A raw completion repeats the prompt and then rambles, so the answer is read as: skip leading
    non-code lines, take the longest run that parses, and refuse when a different top-level block
    follows it. Refusing a different second block keeps an appended extra function a wrong answer.
    An exact repetition of the same block is the same answer repeated, so it still counts.
    """
    lines = content.strip().splitlines()

    def parsable_from(start: int) -> tuple[str, int] | None:
        for end in range(len(lines), start, -1):
            block = "\n".join(lines[start:end]).rstrip()
            try:
                ast.parse(block)
            except SyntaxError:
                continue
            return block, end
        return None

    for start in range(len(lines)):
        if not CODE_START.match(lines[start]):
            continue
        found = parsable_from(start)
        if found is None:
            continue
        block, end = found
        following = next((index for index in range(end, len(lines)) if CODE_START.match(lines[index])), None)
        if following is None:
            return block
        repeated = parsable_from(following)
        if repeated is not None and ast.dump(ast.parse(repeated[0])) == ast.dump(ast.parse(block)):
            return block
        return None
    return None


def _rewrite_correct(content: str, expected: str) -> bool:
    """Whether the answer is exactly the expected function, ignoring an echoed instruction above it.

    A raw completion may repeat the prompt before answering, so leading prose is dropped. Anything the
    model adds after the function is a wrong answer, which keeps an appended second function failing.
    """
    block = _first_parsable_block(content)
    if block is None:
        return False
    try:
        return ast.dump(ast.parse(block)) == ast.dump(ast.parse(expected.strip()))
    except SyntaxError:
        return False


def _workload_context(base: str, settings: Settings, cache: dict[int, str], post: JsonPost | None = None) -> str:
    """The launcher tree as one context string, read and tokenized once per token budget.

    The text does not change between candidates or rounds, so reading it per candidate would only spend
    server time before the timed workload runs.
    """
    send = json_post if post is None else post
    cached = cache.get(settings.context_tokens)
    if cached is not None:
        return cached
    files = sorted((project_cfg.SCRIPTS_DIR / "launchers").rglob("*.py"))
    context = "\n".join(f"# File: {path.name}\n{path.read_text(encoding='utf-8')}" for path in files)
    tokens = send(f"{base}/tokenize", {"content": context}, settings.timeout)["tokens"]
    rendered = send(f"{base}/detokenize", {"tokens": tokens[: settings.context_tokens]}, settings.timeout)["content"]
    cache[settings.context_tokens] = rendered
    return rendered


def _workloads(
    base: str, settings: Settings, round_index: int, cache: dict[int, str], post: JsonPost | None = None
) -> list[Workload]:
    """the function to edit comes last, because a raw completion continues whatever the prompt ends.

    with: the model carried on writing the reference file
    instead of editing the function.
    """
    context = _workload_context(base, settings, cache, post)
    target = _source_block(9000 + round_index)
    return [
        Workload(
            "generation", f"Implement a Python bounded queue with capacity {11 + round_index}. Explain edge cases.", 0
        ),
        Workload(
            "rewrite",
            f"Rewrite the function at the end of this file, changing negative amount to invalid amount. "
            f"Return only the complete function, without fences or commentary.\n\n"
            f"Reference module for style only:\n{context}\n\n"
            f"Function to rewrite:\n{target}\n\nRewritten function:\n",
            settings.context_tokens,
            target.replace("negative amount", "invalid amount"),
            output_tokens=256,
            stop=("\n# File:",),
        ),
    ]


def _warmup(lifecycle: BenchmarkLifecycle, base: str, settings: Settings) -> None:
    lifecycle.warmup(
        lambda: json_post(
            f"{base}/completion",
            {
                "prompt": "Describe a red bicycle.",
                "n_predict": 32,
                "temperature": 0,
                "cache_prompt": False,
                "ignore_eos": True,
            },
            settings.timeout,
        )
    )


def _measure_workload(
    lifecycle: BenchmarkLifecycle,
    base: str,
    candidate: Candidate,
    workload: Workload,
    settings: Settings,
    output: RunPaths,
    report: dict[str, Any],
    log: Path,
    options: dict[str, str],
    round_index: int,
) -> None:
    """Generation keeps no stop sequence: a raw completion echoes the instruction, so a stop.

    on code shape would cut before the answer. The rewrite stops at the next reference
    file header instead, which only follows a completed function.
    """
    depth = len(json_post(f"{base}/tokenize", {"content": workload.prompt}, settings.timeout)["tokens"])
    request_started = time.perf_counter()
    print(f"[REQUEST] {candidate.name}/{workload.kind}: {depth} input tokens", flush=True)
    response, timing = lifecycle.measure(
        lambda: json_post(
            f"{base}/completion",
            {
                "prompt": workload.prompt,
                "n_predict": workload.output_tokens or settings.output_tokens,
                "temperature": 0,
                "seed": 42,
                "cache_prompt": False,
                "ignore_eos": workload.expected is None,
                "stop": list(workload.stop),
            },
            settings.timeout,
        )
    )
    timings: dict[str, Any] = response["timings"]
    result = {
        **timing,
        "candidate": candidate.name,
        "options": options,
        "round": round_index,
        "category": context_category(depth),
        "workload": workload.kind,
        "requested_context_tokens": workload.requested_depth,
        "actual_prompt_tokens": depth,
        "seconds": time.perf_counter() - request_started,
        "timings": timings,
        "content": response["content"],
        "log": str(log),
        "cache_prompt": False,
        "pool_state": "after unrelated warmup" if workload.kind == "generation" else "after warmup and generation",
        "correct": _rewrite_correct(response["content"], workload.expected) if workload.expected else None,
    }
    drafts = timings.get("draft_n")
    accepted = timings.get("draft_n_accepted")
    if drafts and accepted is not None:
        result["draft_acceptance"] = round(int(accepted) / int(drafts), 3)
    report["results"].append(result)
    acceptance = f" acc={result['draft_acceptance']:.2f}" if "draft_acceptance" in result else ""
    print(
        f"[RESULT] {candidate.name} {result['category']}/{workload.kind} depth={depth} "
        f"correct={result['correct']} seconds={result['seconds']:.2f} decode="
        f"{timings.get('predicted_per_second', 0):.1f}{acceptance}",
        flush=True,
    )
    (output.artifacts / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def _run_candidate(
    conf: LlamaConfig,
    output: RunPaths,
    report: dict[str, Any],
    settings: Settings,
    candidate: Candidate,
    round_index: int,
    cache: dict[int, str],
) -> None:
    print(f"[RUN] round {round_index + 1}/{settings.rounds}: {candidate.name}", flush=True)
    options = candidate.options()
    trial = speculation_config(conf, options)
    log = output.logs / f"{round_index}-{candidate.name}.log"
    setup_started = time.perf_counter()
    lifecycle = None
    try:
        with running_server(trial, log, title="Ngram comparison") as (base, _command, process):
            lifecycle = BenchmarkLifecycle(lambda: f"{process.pid}:{candidate.name}" if process.poll() is None else "")
            lifecycle.adopt_prepared(time.perf_counter() - setup_started)
            _warmup(lifecycle, base, settings)
            for workload in _workloads(base, settings, round_index, cache):
                _measure_workload(
                    lifecycle, base, candidate, workload, settings, output, report, log, options, round_index
                )
    finally:
        if lifecycle is not None:
            report.setdefault("setups", []).append(
                {key: value for key, value in lifecycle.record().items() if key != "requests"}
            )


def _build_parser() -> argparse.ArgumentParser:
    """a profile is a model contract. The build is the engine, so the two are chosen apart."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--context-tokens", type=int, default=1024)
    parser.add_argument("--output-tokens", type=int, default=128)
    parser.add_argument(
        "--timeout",
        type=float,
        default=600,
        help="Per-request timeout in seconds. Long-context prompts need more: prefill here runs about 163 tokens/s, "
        "so a 130k-token prompt needs roughly 900 s before decode starts",
    )
    parser.add_argument("--candidates", nargs="+", choices=[candidate.name for candidate in CANDIDATES])
    parser.add_argument("--profile", default="inkling", help="llama.cpp profile to run under")
    parser.add_argument("--build", help="llama.cpp build name, for example rocm-lemonade. Default is the rolling one.")
    parser.add_argument("--mtp-depths", nargs="+", type=int, help="sweep spec-draft-n-max over these depths")
    parser.add_argument("--mtp-p-mins", nargs="+", type=float, help="sweep spec-draft-p-min over these gates")
    parser.add_argument(
        "--mini",
        action="store_true",
        help="Smoke settings: 1024-token context, current candidate only, 1 repeat. "
        "Exercises every code path in seconds",
    )
    return parser


def _settings_from_args(args: argparse.Namespace) -> Settings:
    if args.mini:
        args.context_tokens = 1024
        args.repeats = 1
        args.candidates = args.candidates or ["current"]
    return Settings(args.repeats, args.context_tokens, args.output_tokens, args.timeout)


def main() -> None:
    """163 tok/s is the measured prefill rate on this machine at 130k depth (2026-12-10 server log).

    and 134 tokens is the measured prompt overhead
    beyond the context slice.
    """
    parser = _build_parser()
    args = parser.parse_args()
    settings = _settings_from_args(args)
    if args.mtp_depths or args.mtp_p_mins:
        depths = args.mtp_depths or [2]
        gates = args.mtp_p_mins or [0.0]
        selected = tuple(
            Candidate(f"mtp{depth}-p{gate:g}", mtp=depth, p_min=gate, minimum=48) for depth in depths for gate in gates
        )
    else:
        selected = tuple(c for c in CANDIDATES if not args.candidates or c.name in args.candidates)
    prefill_seconds = (settings.context_tokens + 134) / 163
    print(
        f"[PLAN] {len(selected)} candidates x {settings.rounds} rounds, {settings.context_tokens} ctx: prefill ~{prefill_seconds:.0f}s each",
        flush=True,
    )
    require_free_session()
    conf = LlamaConfig(profile_name=args.profile, build_name=args.build, profiles=ALL_LLAMACPP_PROFILES)
    output = BenchmarkPaths(__file__).new_run()
    report: dict[str, Any] = {
        "model": str(conf.model),
        "build": str(conf.build_dir),
        "server_capacity": int(conf.profile.extra_args.get("ctx-size", 0)),
        "results": [],
        "settings": {
            "rounds": settings.rounds,
            "context_tokens": settings.context_tokens,
            "output_tokens": settings.output_tokens,
            "temperature": 0,
            "seed": 42,
            "candidates": [candidate.name for candidate in selected],
        },
    }
    with report_run(
        output, "llamacpp/benchmark_ngram", "mixed-context", reasoning="not applicable (raw completion)"
    ) as run_report:
        print(f"[OUTPUT] {output.root}", flush=True)
        started = time.perf_counter()
        contexts: dict[int, str] = {}
        try:
            for round_index in range(settings.rounds):
                for candidate in measured_order(selected, round_index):
                    _run_candidate(conf, output, report, settings, candidate, round_index, contexts)
            if any(result["correct"] is False for result in report["results"]):
                raise RuntimeError("One or more source rewrites failed grading; see results.json")
        finally:
            report["total_seconds"] = time.perf_counter() - started
            (output.artifacts / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        reporting.record_inputs(run_report, frameworks=("llamacpp",), models={"chat": conf.model})


if __name__ == "__main__":
    consent.require(BENCHMARK_SECONDS)
    with timed("llamacpp/benchmark_ngram"):
        main()
