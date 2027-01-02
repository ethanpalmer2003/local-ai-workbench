# Model/profile comparisons

- Scope: cross-engine comparison of model and profile choices. Defaults stay in the [defaults map](../config/README.md#defaults-and-overlay).
- Owner: [benchmark guide](README.md)
- Artifacts: `data/benchmarks/`

## Method

- Runners: `src.benchmarks.llamacpp.benchmark_llamacpp_profiles`, `src.benchmarks.coding_agent.strata_profiles`
  and `src.benchmarks.inference_engines.benchmark_coding_engines`.
- [Comparison vectors](COMPARISON-VECTORS.md) name the dimensions a result may vary on. Match hashes,
  tokenizer, context, sampling, KV, FA, speculation, reasoning and token limits.
- Build comparisons run on the configured default models, so only the build changes. A non-default model
  gets one check on the default build, never across every build.
- Refuse conflicting sessions, warm up, alternate order and separate startup/model loading from measurements.

## Latest tracked comparison

### Qwen4: PolyStrata against Strata on the RX 7800 XT

The 2026-12-26 run used Unsloth UD-IQ4_XS, shared Q8_0 PLE, 131072 context, temperature 0, seed 42,
reasoning off and one request at a time. It compared tracked Strata against PolyStrata's generated setup.

| Setting | PolyStrata | Strata |
| --- | --- | --- |
| Engine | `strata-poly` 0.1.66 HIP | `strata-q4-lite` 0.1.83 |
| Weights | original GGUF and Q8 PLE | converted pack and trunk, Q8 PLE |
| KV | `q8_0`, whole cache reserved | `int8` |
| Prompt chunk | default `--prompt-batch 1024` | tracked `--prefill 4096` |
| Experts | 4650 VRAM, 5.7 GiB mapped hot budget | 4241 VRAM, 9.9 GiB pinned RAM copy |
| MTP | embedded 2-bit shortlist, 152 MiB | separate Q8_0 runtime, 1041 MiB |
| Measured | decode and cold prefill lead | slower decode and prefill |

PolyStrata got `--context 131072` and `--kv q8_0`. Its setup added `--kv-whole`, 1280 MiB WDDM reserve
and a 7 GiB RAM keep. Strata uses this repo's tracked profile with `--prefill 4096`, `--kv int8`,
1024 MiB reserve and the MTP runtime, not engine defaults.

## Decision

PolyStrata is the tracked default backend: decode ties, prefill is faster, load is about 9 s
against 37-40 s, and no conversion or hardlink is needed. Strata may close the gap with `--prefill auto`
and more RAM. Strata's converted model files are retired.

## Limits

A single PolyStrata/Strata repeat leaves a few seconds of noise, so small gaps are not a ranking.
Re-run the pair when either build changes, and retain failures and incomplete matrices.

## Related

[Coding engine ranking](CODING-ENGINE-RANKING.md), [comparison vectors](COMPARISON-VECTORS.md),
[llama.cpp tuning](../config/llamacpp/TUNING.md), [Strata configuration](../config/strata/README.md).
