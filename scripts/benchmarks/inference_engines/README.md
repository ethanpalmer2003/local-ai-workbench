# LLM inference engine benchmark

- Generic cross-engine runner: `scripts.benchmarks.inference_engines.benchmark_coding_engines` runs one coding corpus with cold and warm requests. It targets `--engine llamacpp` (a configured profile/build) or `--engine endpoint` (any OpenAI-compatible server, including Strata, Lemonade and KoboldCpp). It reports cold prefill, warm prefill, decode, TTFT and draft acceptance from each server's own timings, making the comparable row across engines.
- The baseline contract uses the tracked model profile, sequential arms, a 128-token request, temperature 0, seed 42 and one discarded warmup sample per arm. Whatever holds a chosen port is stopped first, so a run never waits on a session.

```text
python -m scripts.benchmarks.inference_engines.benchmark_coding_engines --engine llamacpp --profile qwen4
```

## Engines here

Membership, status and evidence for every engine: [the roster](GENERATED-LLM-ENGINES.md). Retest procedure
and per-engine owners: [LLM engines](LLM-ENGINES.md).

## Loom probe

`python -m scripts.benchmarks.inference_engines.loom_probe --device <uri>` starts `loom-serve` with the cached
0.5B card, waits for its ready event, then reads `/v1/status` . A failed registration returns at once with the
compiler error it carries, so a broken port costs a second rather than a timeout. The broken retest uses it,
and a Loom pass means a model registered, not just a server that stayed up.

## Engines to try

Queued, neither installed: [trial engines](TRIAL-ENGINES.md).

## Measured

Dated per-build numbers live in run artifacts under `data/benchmarks/llm/` and in the
[roster](GENERATED-LLM-ENGINES.md) evidence fields. Re-run the cross-engine runner instead of quoting a stale row.

## Metric scope

Each arm reports native server `timings` : prefill tok/s, decode tok/s and TTFT, plus parsed prompt-cache
reuse per arm. HTTP request time is not decode throughput, and this is a paired comparison, not a ranking. Every
run records startup, warmup, samples, settings, failures and logs under `data/benchmarks/llm/` .

The retired llama.cpp build sweep was deleted with its sources.
