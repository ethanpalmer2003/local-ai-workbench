# Model/profile comparisons

- Scope: cross-engine comparison of model and profile choices. Defaults stay in the [defaults map](../config/README.md#defaults-and-overlay).
- Owner: [benchmark guide](README.md)
- Artifacts: `data/benchmarks/`

## Method

### Runners and scope

- llama.cpp profile runner: `scripts.benchmarks.llamacpp.benchmark_llamacpp_profiles`. Strata runner: `scripts.benchmarks.coding_agent.strata_profiles`.
- One coding corpus across engines: `scripts.benchmarks.inference_engines.benchmark_coding_engines` runs cold and warm requests per task and reports cold prefill, warm prefill, decode, TTFT and draft acceptance from each server's own timings. `--engine llamacpp` starts a profile `--engine endpoint` dials any OpenAI-compatible server ([scope](inference_engines/README.md)).
- The cross-engine build sweep was retired. Hipfire is untested on Windows. TabbyAPI/ExLlamaV3 is Linux-only and untested here; its ROCm and wheel constraints live in the [engine record](../config/shared/inference_engines.yaml).
- Native workload: live/opt-in. Refuse conflicting sessions, warm up, alternate order and separate startup/model loading from measurements.

### Controls

- [Comparison vectors](COMPARISON-VECTORS.md) name every dimension a result may vary on, including quantization, vendor quantization, weight layout and the memory envelope. One comparison holds all but one fixed.
- Match hashes, tokenizer, context, sampling, KV, FA, speculation, reasoning, token limits.
- Build comparisons run on the configured default models, so only the build changes. The [defaults map](../config/README.md#defaults-and-overlay) lists the selections. The llama.cpp coding builds are the ROCm builds taken from Lemonade's release assets. Lemonade's own server is a separate language-practice framework measured with Gemma.
- A non-default model such as Ming gets one check on the default build, never across every build.

## Results

### Short-context evidence

- Short-context evidence cannot establish filled-context performance. Reused prompts/cache conditions must be explicit.
- Strata's configured profile and context settings are owned by [tuning](../config/strata/TUNING.md).
- Qwen4-35B-A3B UD-IQ3_XXS, 2026-12-03:
  - Setup: llama.cpp `qwen4` with `--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU` and `--no-jinja`. The GGUF chat template fails jinja parsing.
  - Placement: 42/42 layers go to Vulkan (15.7 GB buffer). The 10.99 GB PLE is mapped and lazily read ([terms](../config/notes/MODEL-MEMORY.md)).

### Ladder

- Ladder: 32K decoded 44.3 tok/s with 976 cold prefill, 0.086 s TTFT. 64K 32.6 and 316 with 0.132 s. 96K 33.0 and 328 with 0.124 s.
- KV grows 0.42, 0.85 and 1.27 GB, so the 64K and 96K arms exceed the 16 GB card and page through WDDM. 32K is the ceiling. 16K was cold-cache.
- Strata 0.1.74 rejected this import. UD-Q4_K_XL ran at 32K with MTP.
- Profile now loads UD-IQ4_XS with `--n-cpu-moe 20`. This row stays the IQ3 fit.
- Gemma IQ4_XS against Q4_0: decode 89.9 against 96.9 tok/s, prefill 3948 against 4430 tok/s (32K). Slower on both, unlike Qwen4 K-quants. IQ kept for chat quality.

### Qwen4: PolyStrata against Strata on the RX 7800 XT

The 2026-12-26 run used Unsloth UD-IQ4_XS, shared Q8_0 PLE, 131072 context, temperature 0, seed 42,
reasoning off and one request at a time. It compared tracked Strata against PolyStrata's
generated setup, not defaults against defaults.

| Setting | PolyStrata | Strata |
| --- | --- | --- |
| Engine | `strata-poly` 0.1.66 HIP | `strata-q4-lite` 0.1.83 |
| Weights | original GGUF and Q8 PLE | converted pack and trunk, Q8 PLE |
| KV | `q8_0`, whole cache reserved | `int8` |
| Prompt chunk | default `--prompt-batch 1024` | tracked `--prefill 4096` |
| Experts | 4650 VRAM, 5.7 GiB mapped hot budget | 4241 VRAM, 9.9 GiB pinned RAM copy |
| MTP | embedded 2-bit shortlist, 152 MiB | separate Q8_0 runtime, 1041 MiB |
| Measured | 88.5 decode, 2080 prefill | 74.6 decode, 1398 prefill |

PolyStrata got `--context 131072` and `--kv q8_0`. Its setup added `--kv-whole`, 1280 MiB WDDM reserve
and a 7 GiB RAM keep. Strata uses this repo's tracked profile with `--prefill 4096`, `--kv int8`,
1024 MiB reserve and the MTP runtime, not engine defaults. A 131072/Q8-KV RustingStrata comparison
measured Vulkan 81.5 decode and 872 prefill against the existing PolyStrata arm at 88.5 decode and
2080 prefill.

Strata's log reports its 23.25 GiB expert arena did not fit in about 17-18 GiB free RAM, and 598 of 837
prompt-lend slots read from disk per chunk. `--prefill auto` reached 78.2 decode and 1614 prefill but
still read all 1171 lend slots. PolyStrata kept 5.7 GiB of cold experts mapped.

## Decision

PolyStrata is the tracked default backend: decode ties within run variance, prefill is faster,
load is about 9 s against 37-40 s, and it needs no conversion or hardlink. Strata may close the gap
with `--prefill auto` and more RAM. Strata's converted model files are retired.

## Limits

- This is a comparison of tracked configuration shapes, not defaults against defaults.
- Superseded `runs/tests/models/` and `runs/tests/harnesses/` were retired to trash (manifest included). Retain failures and incomplete matrices.

## Related

[Coding engine ranking](CODING-ENGINE-RANKING.md), [comparison vectors](COMPARISON-VECTORS.md), [configuration rationale](../config/llamacpp/TUNING.md), [Strata tuning](../config/strata/TUNING.md).
