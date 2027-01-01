# LLM inference engine benchmark

- Generic cross-engine runner: `scripts.benchmarks.inference_engines.benchmark_coding_engines` runs one coding corpus with cold and warm requests. It targets `--engine llamacpp` (a configured profile/build) or `--engine endpoint` (any OpenAI-compatible server, including Strata, Lemonade and KoboldCpp). It reports cold prefill, warm prefill, decode, TTFT and draft acceptance from each server's own timings, making the comparable row across engines.
- The baseline contract uses the tracked model profile, sequential arms, a 128-token request, temperature 0, seed 42 and one discarded warmup sample per arm. Whatever holds a chosen port is stopped first, so a run never waits on a session.
- Identical measurement arguments are refused unless `--rerun` is passed. The guard keys engine, model, contract and settings in shared cache.

```text
python -m scripts.benchmarks.inference_engines.benchmark_coding_engines --engine llamacpp --profile qwen4
```

## Engines and results

- Membership, status and evidence for every engine: [the roster](GENERATED-LLM-ENGINES.md). Retest procedure and per-engine owners: [LLM engines](LLM-ENGINES.md).
- Queued engines are the untested rows in [the roster](GENERATED-LLM-ENGINES.md) and [inference_engines.yaml](../../config/shared/inference_engines.yaml). a trial proves startup and one installed GGUF before any comparison row.
- Evidence rungs and superseded runs: [the ladder](GENERATED-EVIDENCE-LADDER.md). the roster Ladder column reads it.
- Dated per-build numbers live in run artifacts under `data/benchmarks/llm/` and in the roster evidence fields. Re-run the cross-engine runner instead of quoting a stale row.

## Loom probe

`python -m scripts.benchmarks.inference_engines.loom_probe --device <uri>` starts `loom-serve` with the cached
0.5B card, waits for its ready event, then reads `/v1/status` . A failed registration returns at once with the
compiler error it carries, so a broken port costs a second rather than a timeout. The broken retest uses it,
and a Loom pass means a model registered, not just a server that stayed up. Loom model cards are published
under [loom-fun](https://huggingface.co/loom-fun/models?sort=downloads#repos) and cached under
`data/llm/loom/<model>/model.json`.

## Decision model backtest (2026-12-23)

Blind noul scoring against known ground truth, one call per case, threshold 0.5:

- Silent drops: 9 snippets from the parent of `65176161`. Six real drops, three internal-flag controls.
- Bias records: 11 census records from `8cfa655e^`. Six OS/GPU-blocked, five clean.
- Calls used the direct Go System One endpoint. See [upstream fixes](../../../notes/UPSTREAM-INDEX.md).

| Model | Silent drops | Bias records | List cost, 20 calls |
| --- | --- | --- | --- |
| Jev 1.16 | 6/9 | 10/11 | $0.000154 |
| Gemini Decision 2 | 7/9 | 11/11 | $0.000326 |
| GPT-6 Luna Decision | 6/9 | 10/11 | $0.000486 |

All three catch every real silent drop. Internal-flag pops score 0.68-0.94 everywhere: snippet-only judging cannot
separate plumbing from client input. The plugin defaults to Gemini Decision 2.

## Metric scope

Each arm reports native server `timings` : prefill tok/s, decode tok/s and TTFT, plus parsed prompt-cache
reuse per arm. HTTP request time is not decode throughput, and this is a paired comparison, not a ranking. Every
run records startup, warmup, samples, settings, failures and logs under `data/benchmarks/llm/` .

The retired llama.cpp build sweep was deleted with its sources.
