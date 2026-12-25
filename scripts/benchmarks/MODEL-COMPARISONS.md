# Model/profile comparisons

- llama.cpp profile runner: `scripts.benchmarks.llamacpp.benchmark_llamacpp_profiles`. Strata runner: `scripts.benchmarks.coding_agent.strata_profiles`.
- One coding corpus across engines: `scripts.benchmarks.inference_engines.benchmark_coding_engines` runs cold and warm requests per task and reports cold prefill, warm prefill, decode, TTFT and draft acceptance from each server's own timings. `--engine llamacpp` starts a profile `--engine endpoint` dials any OpenAI-compatible server ([scope](inference_engines/README.md)).
- The cross-engine build sweep was retired and deleted. Hipfire is untested on Windows and TabbyAPI has no route.
- Active default profiles and context settings live in the [defaults map](../config/notes/DEFAULTS.md).

- Native workload: live/opt-in. Refuse conflicting sessions, warm up, alternate order and separate startup/model loading from measurements.
- [Comparison vectors](COMPARISON-VECTORS.md) name every dimension a result may vary on, including quantization, vendor quantization, weight layout and the memory envelope. One comparison holds all but one fixed. The per-model engine ranking and its dated builds live in [coding engine ranking](CODING-ENGINE-RANKING.md).
- Match hashes, tokenizer, context, sampling, KV, FA, speculation, reasoning, token limits.
- Build comparisons run on the configured default models, so only the build changes. The
  [defaults map](../config/notes/DEFAULTS.md) lists the selections. The llama.cpp coding builds are the
  ROCm builds taken from Lemonade's release assets. Lemonade's own server is a separate
  language-practice framework measured with Gemma.
- A non-default model such as Ming gets one check on the default build, never across every build.

## Short-context evidence cannot establish

- Short-context evidence cannot establish filled-context performance. Reused prompts/cache conditions must be explicit.
- Strata's configured profile and context settings are owned by [tuning](../config/strata/TUNING.md).
- Qwen4-35B-A3B UD-IQ3_XXS, 2026-12-03:
  - Setup: llama.cpp `qwen4` with `--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU`
    and `--no-jinja`. The GGUF chat template fails jinja parsing.
  - Placement: 42/42 layers go to Vulkan (15.7 GB buffer). The 10.99 GB PLE is mapped and lazily
    read ([terms](../config/notes/MODEL-MEMORY.md)).

## Ladder

  - Ladder: 32K decoded 44.3 tok/s with 976 cold prefill, 0.086 s TTFT. 64K 32.6 and 316 with
    0.132 s. 96K 33.0 and 328 with 0.124 s.
  - KV grows 0.42, 0.85 and 1.27 GB, so the 64K and 96K arms exceed the 16 GB card and page through
    WDDM. 32K is the ceiling. 16K was cold-cache.
  - Strata 0.1.74 rejected this import. UD-Q4_K_XL ran at 32K with MTP.
  - Profile now loads UD-IQ4_XS with `--n-cpu-moe 20`. This row stays the IQ3 fit.
- Gemma IQ4_XS against Q4_0: decode 89.9 against 96.9 tok/s, prefill 3948 against 4430 tok/s (32K). Slower on both, unlike Qwen4 K-quants. IQ kept for chat quality.

## Configuration rationale, Strata tuning

- [Configuration rationale](../config/llamacpp/TUNING.md), [Strata tuning](../config/strata/TUNING.md).
- New outputs follow `data/benchmarks/`. Superseded `runs/tests/models/` and `runs/tests/harnesses/` were retired to trash (manifest included). Retain failures and incomplete matrices.
