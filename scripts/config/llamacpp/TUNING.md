# llama.cpp tuning

- Owners: [profiles](profiles.py), [defaults](defaults.ini), [sampling sources](SAMPLING.md), [build selection](../launcher_base.py).
- `defaults.ini` holds the repeated flags. A model INI keeps its sampling and reasoning, and engine defaults cover the rest. Every sampling value and its source: [sampling](SAMPLING.md).
- Profile values override INI. The launcher supplies the model. Sampling or reasoning may override startup defaults.
- Coding default: `qwen4` (Qwen4-35B-A3B UD-IQ4_XS, 128K, Q8 KV, FA on, one slot, reasoning on, effort low) on the rolling **vulkan** build, the llama.cpp default for every use ([builds](BUILDS.md)). `glimmer` also defaults to 128K. The Lemonade *server* is a different framework.
- Profiles: `qwen4` (MoE), `glimmer` (dense, no offload), `glimmer-offload` (one CPU FFN layer). Dense profiles use `--fit off`. `glimmer` refuses launch when free VRAM is short, because WDDM spilling halves decode.

| Choice | Evidence / limitation |
| --- | --- |
| MTP depth 2 | Rotated 2/3/4 averaged 37.16/35.87/35.42 tok/s, depth 2 fastest. Qwen4 depth 3 measured slower. See [model memory](../notes/MODEL-MEMORY.md). Short scope, not universal |
| Ngram 24/48/64 are engine defaults | Those three flags restate stock values, so only `spec-type` turns the drafter on. Which flag sets MTP depth: [model memory](../notes/MODEL-MEMORY.md) |
| Qwen4 MTP + ngram | `qwen4` runs UD-IQ4_XS with `--n-cpu-moe 20`: `draft-mtp,ngram-mod`, MTP depth 2, ngram 24/48/64. IQ3_XXS decoded 26.0 then 45.4 with 54.2% MTP acceptance. Strata 27.8 then 40.7. In the 2026-12-08 screen, long context: IQ4_XS 45.7/45.6, against Q4_K_XL 22.6/17.4 with a step at 32768. Recheck newer builds before treating the K-quant gap as permanent. `--moe-cache-mib 2048` drops Q4 to 9.3 at 32K |
| Qwen4 `--moe-cache-fit` | 2026-12-17, Vulkan b13435 (`0c93da0d7`), `qwen4` at 32K: kept `-ot`, `--n-cpu-moe 20` and `mmap`, picked `--moe-cache-mib 2288` and `-ub 2048`. Probe decoded 43 tokens at 7.6 tok/s, 37.7 tok/s prefill, 15.29 GiB VRAM. Matches the cache slowdown above. Keep the flag off for Qwen4 (`runs/framework-state/llamacpp/moe-cache-fit-20261217/`) |
| Q8 K/V | Faster decode than f16 on ROCm: 59.6 against 35.1 tok/s at 32K, 510 against 584 prefill. Quality and Q4 KV unevaluated |
| Prefill measured | One cold request per prompt `prompt_per_second` sits next to decode with `cache_n` showing reuse. At 32K: 505 tok/s cold prefill, 63.3 s TTFT |
| GPU layers 99 | Full-offload cap. Not a layer sweep |
| KV offload | Keep KV in VRAM. `--no-kv-offload` (`-nkvo`) is not viable for speed. 2026-12-21, Glimmer 1.5 30B UD-IQ3_XXS on RX 7800 XT 16 GB, Vulkan 13559 (`6a72ead81`), q8_0 KV, FA on, single run. GPU KV vs `-nkvo`: pp512 595 vs 604 tok/s shallow and 543 vs 553 at 4096 depth. Decode 32.1 vs 17.0 tok/s (tg32) and 30.5 vs 13.9 (tg16 at 4096 depth). KV buffers moved from Vulkan0 to CPU. Compute buffers stayed in VRAM. Size context to fit VRAM |
| Flash Attention | Compatibility only. Speed and quality unmeasured |
| One slot | Interactive choice. No ngram restriction implied |

## 128K screen, 2026-12-27

| Item | Measurement |
| --- | --- |
| MoE cache | Vulkan b13584 (`30b3543c9`), `qwen4` at 128K: `moe-cache-tune.py` at 1664/2368 MiB and shares 0/0.5/0.95 gave 23.6-27.5 tok/s against 44.9 baseline. Keep cache off |
| MoE split | `--n-cpu-moe 18` gave 24.5 decode / 219.7 prefill on the coding contract against 34.2 / 438.3 for 20. Keep 20 |
| Dense | Glimmer 1.5 30B UD-IQ3_XXS: `glimmer` no offload 29.0 decode / 514.8 prefill. `glimmer-offload` (`--n-cpu-ffn 1`) 25.4 / 499.5. four FFN layers 17.6 / 483.8. One-layer offload costs 12% decode |

- Faults: [builds](BUILDS.md).
- Context tiers come from one place, `scripts/config/shared/contexts.py`: `QUICK` 32768 for an
  initial screen only, then `REPO_LIGHT` 131072, `REPO_MEDIUM` 262144 and `REPO_HEAVY` 524288.
  `REPO_WORK` is `REPO_LIGHT`, the default tier for every coding profile and run. Below 128K is
  unusable for repo work.
- Measured decode / prefill: 32K llama.cpp 45.7/60.6 and Strata 70.4/537, 128K 45.6/57.6 and
  69.1/537, 256K 36.2/47.9 at `--n-cpu-moe 28` and 71.2/336, 512K Strata 64.5/303. `qwen4` and
  `glimmer` both default to `REPO_WORK`. A run changes it with `--context-size`, whose choices are
  the same four numbers.
- Legacy ngram 32/4/8 is a named profile. Do not merge unrelated screens into a stronger claim.
- Rewrite correctness remeasured 2026-12-10 at 32768 depth (run `1796965613593464400`): all three
  correct. Rewrite decode current 39.7 tok/s (0.70 acceptance), legacy 52.7 (0.76), mtp-only 59.1
  (0.90).

## The earlier all-fail grading

- The earlier all-fail grading was continuation into the next reference file, fixed by a Rewritten
  function header, a stop at the next file header, and repetition-tolerant grading. A 130k rerun
  needs `--timeout 1200` and a slice of at most 130600 tokens.
- Screens recorded 2026-10-04: MTP evidence (../../runs/tests/llamacpp/benchmark_speedbench/verified/1791093433528713400/artifacts/comparison.md), copy evidence (../../runs/tests/llamacpp/benchmark_ngram/no-gain/1791087672992167800/artifacts/comparison.md).
- [HRX limits](windows/HRX.md), [model benchmarks](../../benchmarks/MODEL-COMPARISONS.md), [pending grids](../../../notes/TODO.md).
