# llama.cpp tuning

- Owners: [profiles](../../launchers/llamacpp/llamacpp_profiles.py), [defaults](defaults.ini), retired model overrides (`retired/swift-q3.ini`), [sampling sources](SAMPLING.md), [build selection](../../launchers/launcher_config.py).
- `defaults.ini` holds the repeated flags. A model INI keeps its sampling and reasoning, and engine defaults cover the rest. Every sampling value and its source: [sampling](SAMPLING.md).
- Profile values override INI. The launcher supplies the model. Sampling or reasoning may override startup defaults.
- Coding default: `inkling` (Inkling 2 Mini IQ3_XXS, 32K, Q8 KV, FA on, one slot, benchmark reasoning low, normal launcher medium) on the rolling **vulkan** build, the llama.cpp default for every use ([builds](BUILDS.md)). The 27B `swift15` arm is retired (profiles in `../../launchers/llamacpp/retired/profiles.py`, weights retired 2026-12-08). Its allocation evidence is unchanged: at 96K Vulkan prefills a 3044-token prompt in 11.5 s against ROCm's 46.7 s (526 against 117 tok/s), while ROCm decodes faster (216 against 199 tok/s fresh, 83 against 71 on a rewrite). At 64K both read about 526 tok/s, so ROCm collapses only above 64K. It wins at 8K. Select it with `--build rocm-lemonade` when the context fits. The Lemonade *server* is a different framework.

| Choice | Evidence / limitation |
| --- | --- |
| MTP depth 2 | Rotated 2/3/4 averaged 37.16/35.87/35.42 tok/s, depth 2 fastest. Qwen4 depth 3 measured slower. See [model memory](../notes/MODEL-MEMORY.md). Short scope, not universal |
| Ngram 24/48/64 are engine defaults | Those three flags restate stock values, so only `spec-type` turns the drafter on. Which flag sets MTP depth: [model memory](../notes/MODEL-MEMORY.md) |
| Qwen4 MTP + ngram | `qwen4` runs UD-IQ4_XS with `--n-cpu-moe 20`: `draft-mtp,ngram-mod`, MTP depth 2, ngram 24/48/64. IQ3_XXS decoded 26.0 then 45.4 with 54.2% MTP acceptance. Strata 27.8 then 40.7. Long context: IQ4_XS 45.7/45.6, against Q4 22.6/17.4 with a step at 32768. `--moe-cache-mib 2048` drops Q4 to 9.3 at 32K |
| Q8 K/V | Faster decode than f16 on ROCm: 59.6 against 35.1 tok/s at 32K, 510 against 584 prefill. Quality and Q4 KV unevaluated |
| Prefill measured | One cold request per prompt `prompt_per_second` sits next to decode with `cache_n` showing reuse. At 32K: 505 tok/s cold prefill, 63.3 s TTFT |
| GPU layers 99 | Full-offload cap. Not a layer sweep |
| Flash Attention | Compatibility only. Speed and quality unmeasured |
| One slot | Interactive choice. No ngram restriction implied |

- Faults: [builds](BUILDS.md).
- Context tiers come from one place, `scripts/config/shared/contexts.py`: `QUICK` 32768 for a first check, then `REPO_LIGHT` 131072, `REPO_MEDIUM` 262144 and `REPO_HEAVY` 524288. `REPO_WORK` is `REPO_LIGHT`, the tier in use. Measured decode / prefill: 32K llama.cpp 45.7/60.6 and Strata 70.4/537, 128K 45.6/57.6 and 69.1/537, 256K 36.2/47.9 at `--n-cpu-moe 28` and 71.2/336, 512K Strata 64.5/303. `qwen4` is the recipe at `QUICK`, `qwen4-repo` the same recipe at `REPO_WORK`. A run changes it with `--context-size`, whose choices are the same four numbers.
- Legacy ngram 32/4/8 is a named profile. Do not merge unrelated screens into a stronger claim.
- Optional `swift15-8k`: short greedy screen rose from 38.02 to 57.26 tok/s versus 96K capacity, with identical 64-token outputs. Use only when complete prompt/history/output fits. Filled-context/everyday-sampling performance remains unverified.
- Screens recorded 2026-10-04: MTP evidence (../../runs/tests/llamacpp/benchmark_speedbench/verified/1791093433528713400/artifacts/comparison.md), copy evidence (../../runs/tests/llamacpp/benchmark_ngram/no-gain/1791087672992167800/artifacts/comparison.md).
- Profile screen 2026-11-11, b1372, short built-in prompts: cold prefill 43.4 tok/s over a 39-token prompt and decode 63.6 tok/s for `swift15`. 48.8 and 25.5 for `swift15-mtp-notemplate`. One run, code prompt spread is wide. Output: ../../runs/benchmarks/llamacpp/benchmark_llamacpp_profiles/unreviewed/1794440590360444400/artifacts/llama-benchmark-summary-20261111-174436.txt
- Long-context screen 2026-11-13, `swift15` against `swift15-nospec` on Vulkan b12363: 39.4 against 28.4 tok/s at 16384 and 44.2 against 26.8 at 32768, warm TTFT 1.3-1.6 s, cold prefill 490 and 431 tok/s. The gain grows with depth while the no-speculation rate stays flat, so the short-prompt ngram result holds at depth. Same day, 32768 against ROCm b1375: prefill 505 against 431 tok/s, decode 51.2 against 43.2 tok/s mean, warm TTFT 1.33 against 1.60 s. The 65536 allocation closes the gap (526 against 551 tok/s), which is where the build switch earns its keep. Output: ../../runs/benchmarks/llamacpp/benchmark_context_stream/inconclusive/1794596215793306500 (32k Vulkan spec), 1794596619011805200 (32k Vulkan nospec), 1794596406205251400 (16k Vulkan), 1794596831140867800 (16k Vulkan nospec), 1794601037578896800 (32k both builds), 1794603717416970300 (64k both builds).
- [HRX limits](HRX.md), [model benchmarks](../../benchmarks/MODEL-COMPARISONS.md), [pending grids](../../../notes/TODO.md).
