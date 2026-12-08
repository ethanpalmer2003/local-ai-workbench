# Qwen4 long context, 2026-12-08

On the 16 GB RX 7800 XT, Strata holds 31.8-34.2 tok/s at 128K-256K. llama.cpp Vulkan falls
from 24.3 to about 11 the moment context passes 32768, and stays flat to 400K.

Same GGUF on both engines: Unsloth UD-Q4_K_XL plus the Q8_0 PLE shard, 31 GB RAM, one
48-token probe unless noted. Strata used `--kv int8`, `--spec 2`, `--expert-cache auto`,
`--vram-reserve-mib 512`.

| Engine | 32K | 128K | 256K | Prefill at 128K |
| --- | ---: | ---: | ---: | ---: |
| llama.cpp Vulkan b13081, `n-cpu-moe 32` | 24.3 | 11.4 | 11.6 | 8.9 |
| llama.cpp Vulkan, speculation off | - | 13.0 | - | 9.7 |
| llama.cpp ROCm Lemonade b13096, `n-cpu-moe 32` | 13.2 | 8.8 | - | 8.1 |
| Strata 0.2.28 q4-lite | 39.7* | 34.2 | 31.8 | 255, 228 at 256K |

`*` Strata 32K from the [PLE review](QWEN4-PLE-2026-12-04.md).

## The step is at 32768, not on a curve

| Context | Decode | Prefill |
| --- | ---: | ---: |
| 32768 | 24.3 | 17.8 |
| 33024 | 10.8 | 9.0 |
| 33792 | 11.3 | 9.1 |
| 40960 | 12.7 | 9.1 |
| 131072 | 11.4 | 8.9 |

Adding 256 tokens to the window halves both decode and prefill, and neither moves again out
to 400K. That is a path switch at exactly 32768, not longer attention.

32768 is the documented threshold where llama.cpp turns on sparse flash attention for this
architecture: "at twice this value we enable the sparse FA. For Qwen4 this value is 32768 ctx"
([CUDA: enable sparse fa for qwen4](https://github.com/ggml-org/llama.cpp/pull/28770)). Qwen4
and deepseek4 are the two models that call `ggml_flash_attn_ext_set_n_kv_max`, so only they
reach that path ([#29281](https://github.com/ggml-org/llama.cpp/issues/29281)). On CUDA the
path cost 1.6x decode until a kernel template fix. On Vulkan it costs 2.2x and has no
equivalent fix, which is why the number is flat instead of declining with depth.

## Settings tried on 2026-12-08, all at `n-cpu-moe 32`

| Change | Context | Decode | Prefill | VRAM |
| --- | ---: | ---: | ---: | ---: |
| `--moe-cache-mib 2048` | 32K | 9.3 | 10.6 | 12.50 |
| `--moe-cache-mib 2048` | 128K | 9.5 | 10.6 | 14.19 |
| `--cache-type-v q4_0` | 128K | 12.3 | 9.2 | 11.85 |
| `--ubatch-size 4096 --batch-size 4096` | 128K | 11.7 | 9.2 | 15.28 |
| KV f16 | 40K | 11.9 | 9.1 | 11.03 |
| `GGML_VK_SUBALLOCATION_BLOCK_SIZE=4 GiB` | 40K | 11.1 | 8.9 | 10.64 |
| same, block size 4 GiB | 128K | 10.5 | 8.6 | 12.14 |

- The MoE cache loses badly. It needs pinned host experts, and this profile mmaps a 36.2 GB
  pack on 31.1 GiB of RAM, so misses upload from pageable memory. It also spends the VRAM
  headroom that keeps the desktop alive.
- KV type is not the step: f16 is no faster than q8_0 at 40K. `q4_0` V is the only gain,
  8% at 128K.
- Vulkan pool fragmentation is not the step here either. The 4 GiB suballocation block that
  restores a 131K cliff on a 7900 XTX
  ([#27734](https://github.com/ggml-org/llama.cpp/issues/27734)) changes nothing on this card.
- Earlier: `n-cpu-moe` 24/28/32/41 at 128K gave 13.0/13.7/11.4/9.4, speculation off gave 13.0,
  and the ROCm Lemonade build was slower than Vulkan at both 32K and 128K.

## Other machines, closest first

- **RX 7800 XT 16 GB, llama.cpp ROCm built for gfx1101, 128K daily**
  ([post](https://sergiiob.dev/posts/rx7800-xt-llama-cpp-benchmarks-moe-context/)). The
  always-on model is a 35B-A3B at 128K with `q8_0/q8_0` KV. Measured there: K-quants are
  about 3x slower than IQ quants on RDNA3 (Q3_K_L 16.8 against UD-IQ3_XXS 52.6 tok/s on a
  23B MoE), because the gfx1101 IQ kernels are the optimized ones.
- **RTX 4060 Ti 16 GB, CUDA, Qwen3.5-35B-A3B UD-Q4_K_L, 64K, `n-cpu-moe 11`:** 40-60 tok/s,
  56.4 on a 1050-token generation
  ([post](https://www.reddit.com/r/LocalLLaMA/comments/1smlvni/qwen3535b_running_well_on_rtx4060_ti_16gb_at_60/)).
  K-quant with CPU experts on a 16 GB card.
- **R9700 32 GB, ROCm, Qwen4 UD-Q6_K_XL + MTP:** 105.8 short, 71.3 at 124K, 67% kept, q8_0
  KV 101.7 and 61.3 ([benchmarks](https://github.com/kr4ckhe4d/local-llm-benchmarks)).
- llama.cpp ROCm on a 128 GB Strix Halo: 19 tok/s at 128K, 13.7 at 256K
  ([halogen issue](https://github.com/peonist-ai/halogen-flash-server/issues/296)). Strata
  0.2.28 there: 47 at 128K. Loom: 82 at 128K.

Our 11.4 at 128K is the lowest figure in that list and the only one with a hard step. Every
comparison above keeps 40-70% of its short-context rate at 128K.

## What is left to try

Two levers are unmeasured here and both aim at the same gap:

- An IQ quant. Unsloth publishes UD-IQ3_XXS at 28.7 GB for Qwen4, and the 7800 XT post says
  the K-quant kernels are the slow ones on gfx1101.
- A ROCm build compiled for gfx1101 with `GGML_HIP_ROCWMMA_FATTN`, `GGML_HIP_GRAPHS` and
  `GGML_HIP_MMQ_MFMA`. The installed `rocm-lemonade` is a generic bundle and lost to Vulkan.

Neither touches the 32768 step, which is backend code.

Recommendation: Strata serves Qwen4 above 32K on this card. Keep llama.cpp at 32K until the
Vulkan sparse path improves.

Logs: `runs/state/logs/shared/qwen4-*` and `strata-*-bench.log`. Strata run folders:
`scripts/benchmarks/output/inference_engines/benchmark_strata_reference/unreviewed/2026-12-08/1796771863359380000`
and `1796772241279298100`.
