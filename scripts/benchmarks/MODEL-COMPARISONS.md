# Model/profile comparisons

- llama.cpp profile runner: `scripts.benchmarks.llamacpp.benchmark_llamacpp_profiles`. Strata runner: `scripts.benchmarks.coding_agents.strata_profiles`.
- One coding corpus across engines: `scripts.benchmarks.inference_engines.benchmark_coding_engines` runs cold and warm requests per task and reports cold prefill, warm prefill, decode, TTFT and draft acceptance from each server's own timings. `--engine llamacpp` starts a profile `--engine endpoint` dials any OpenAI-compatible server ([scope](inference_engines/README.md)).
- Strata vs Avalon on identical Strata IQ2_XS weights: `scripts.benchmarks.inference_engines.benchmark_strata_avalon` (Strata keeps MTP/cache, Avalon cannot use either on this quant).
- The cross-engine build sweep was retired and deleted. Hipfire and TabbyAPI/ExLlamaV3 skip on Windows and need non-GGUF weights, so Swift IQ3_XXS numbers stay llama.cpp-only.
- Current default profile: `inkling`. The 27B `swift15` arm is retired, with its profiles in `scripts/launchers/llamacpp/retired/profiles.py` and its weights retired 2026-12-08.

```powershell
python -m scripts.benchmarks.llamacpp.benchmark_llamacpp_profiles --builds vulkan rocm-lemonade --profiles swift15-8k --prompt-set prose --max-tokens 64 --warmup-tokens 64 --repeats 3
```

- Native workload: live/opt-in. Refuse conflicting sessions, warm up, alternate order and separate startup/model loading from measurements.
- [Comparison vectors](COMPARISON-VECTORS.md) name every dimension a result may vary on, including quantization, vendor quantization, weight layout and the memory envelope. One comparison holds all but one fixed. The per-model engine ranking and its dated builds live in [coding engine ranking](CODING-ENGINE-RANKING.md).
- Match hashes, tokenizer/template, context occupancy/capacity, sampling, KV type, FA, speculation, reasoning and token limits. Request count alone is insufficient.
- Build comparisons run on the configured default model, so only the build changes: Breeze 2 for AudioCpp and `swift15` for llama.cpp coding builds. The llama.cpp coding builds are the ROCm builds taken from Lemonade's release assets. Lemonade's own server is a separate language-practice framework measured with Gemma. A non-default model such as Ming gets one check on the default build, never across every build.
- Short-context evidence cannot establish filled-context performance. Reused prompts/cache conditions must be explicit.
- Latest paired easy Pi task: both Strata Swift and 27B passed 8/8. Timings and token totals are in [outcomes](../tests/notes/OUTCOMES.md).
- The retired Strata Flash Next profile pair is preserved in trash. Current Strata serves Inkling at 32K ([tuning](../config/strata/TUNING.md)).
- Strata vs Avalon, that pair (2-5 samples, n-max 2): Strata decode 22.9 tok/s, prefill 110.5, TTFT 27.4 s. Avalon 27.6-34.1, prefill 61-65, TTFT 46-49 s. Variance is real (Avalon measured 22.4→34.1 across runs). No winner from one pair.
- Strata CPU-expert residency is unavailable here: `--resident-cpu-experts` needs the whole 24.90 GiB complement in RAM, but 24.35 GiB available minus the 8 GiB headroom leaves ~16-20 GiB, so the engine exits rather than degrading. `--kv-grow` also fails: the 4.09 GiB mapping runs out of VRAM down to 0.97 GiB. The 22.9 baseline is Strata's best configuration here.
- Avalon prompt caching needs `--cache-ram` explicitly: its default is 0 when the model exceeds RAM. At 1024 MiB it reuses only 15 of 3025 tokens, so TTFT stays ~46 s. Prefill, not decode, dominates wall time.
- The 48 GiB manual page file (96 GiB max, 2.7 GiB peak) already exceeds what "System managed" would allocate. Strata's page-file advice does not apply and changing it would likely reduce the commit budget.
- Inkling 2 Mini fully resident, 2026-12-03: llama.cpp `inkling` (Unsloth IQ3_XXS, 49/49 layers on the RX 7800 XT, 12.2 GB buffer) decoded 50.0 tok/s at 32K, with 906 tok/s cold prefill and 0.135 s TTFT. Strata served the same GGUF in place through the `strata-inkling` shape on its 0.1.73 hip-rdna3 engine at 32K on 2026-12-04. The load-and-answer probe returned a completion and decoded 48.2 tok/s over 8 tokens, but long-task prefill, sustained decode and VRAM headroom are unmeasured. This is a fit check, not a ranking.
- Qwen4-35B-A3B UD-IQ3_XXS, 2026-12-03: llama.cpp `qwen4` with `--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU` and `--no-jinja` (the GGUF's chat template fails jinja parsing). 42/42 layers go to Vulkan (15.7 GB buffer) and the 10.99 GB PLE is mapped and lazily read ([terms](../config/notes/MODEL-MEMORY.md)). The ladder: 32K decoded 44.3 tok/s with 976 cold prefill, 0.086 s TTFT. 64K 32.6 and 316 with 0.132 s. 96K 33.0 and 328 with 0.124 s. KV grows 0.42, 0.85 and 1.27 GB, so the 64K and 96K arms exceed the 16 GB card and page through WDDM. 32K is the ceiling. 16K was cold-cache. Strata 0.1.74 rejected this import. UD-Q4_K_XL ran at 32K with MTP ([review](../../notes/reviews/QWEN4-PLE-2026-12-04.md)). The profile now loads UD-Q4_K_XL with `--n-cpu-moe 20`. This row stays the IQ3 fit.
- [Configuration rationale](../config/llamacpp/TUNING.md), [Strata tuning](../config/strata/TUNING.md).
- New outputs follow `runs/benchmarks/`. Superseded `runs/tests/models/` and `runs/tests/harnesses/` were retired to trash (manifest included). Retain failures and incomplete matrices.
