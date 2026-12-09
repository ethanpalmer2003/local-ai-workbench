# Qwen4 long context, 2026-12-08

Two separate faults, and neither is this machine:

1. **Model level.** UD-Q4_K_XL is a K-quant, and on gfx1101 the llama.cpp K-quant kernels are
   about 3x slower than the IQ ones. Another RX 7800 XT measures exactly that.
2. **Engine level.** llama.cpp switches Qwen4 to sparse flash attention once context passes
   32768, and on Vulkan that path costs 2.2x. Strata has no such step.

Same GGUF on both engines: Unsloth UD-Q4_K_XL plus the Q8_0 PLE shard, 31 GB RAM, one
48-token probe unless noted. Strata used `--kv int8`, `--spec 2`, `--expert-cache auto`,
`--vram-reserve-mib 512`.

| Engine | 32K | 128K | 256K | Prefill at 128K |
| --- | ---: | ---: | ---: | ---: |
| llama.cpp Vulkan b13081, `n-cpu-moe 32` | 24.3 | 11.4 | 11.6 | 8.9 |
| llama.cpp ROCm Lemonade b13096, `n-cpu-moe 32` | 13.2 | 8.8 | - | 8.1 |
| Strata 0.2.28 q4-lite | 39.7* | 34.2 | 31.8 | 255, 228 at 256K |

`*` Strata 32K from the [PLE review](QWEN4-PLE-2026-12-04.md).

## Problem 1, the K-quant

The closest published machine is the same card: **RX 7800 XT 16 GB, llama.cpp ROCm built for
gfx1101, 128K always-on**
([post](https://sergiiob.dev/posts/rx7800-xt-llama-cpp-benchmarks-moe-context/)). Its measured
finding is that K-quants lose to IQ quants by about 3x on RDNA3, because the gfx1101 IQ
decompression kernels are the optimized ones: Q3_K_L 16.8 against UD-IQ3_XXS 52.6 tok/s on a
23B MoE, and its daily 128K model is an IQ3_XXS 35B-A3B. A K-quant costs here even before
context.

## Problem 2, the 32768 step

| Context | Decode | Prefill |
| --- | ---: | ---: |
| 32768 | 24.3 | 17.8 |
| 33024 | 10.8 | 9.0 |
| 33792 | 11.3 | 9.1 |
| 40960 | 12.7 | 9.1 |
| 131072 | 11.4 | 8.9 |

Adding 256 tokens halves decode and prefill together, and neither moves again out to 400K. That
is a path switch, not longer attention.

32768 is the documented point where llama.cpp enables sparse flash attention for Qwen4: "at
twice this value we enable the sparse FA. For Qwen4 this value is 32768 ctx"
([PR #28770](https://github.com/ggml-org/llama.cpp/pull/28770)). Qwen4 and deepseek4 are the
two models that call `ggml_flash_attn_ext_set_n_kv_max`, so only they reach that path
([#29281](https://github.com/ggml-org/llama.cpp/issues/29281)). On CUDA it cost 1.6x decode
until a kernel template fix. On Vulkan it costs 2.2x and has no fix, which is why the figure is
flat instead of falling with depth. Strata implements the same attention but not this step, and
holds 34.2 at 128K and 31.8 at 256K.

## Settings tried on 2026-12-08, all at `n-cpu-moe 32`

| Change | Context | Decode | Prefill | VRAM |
| --- | ---: | ---: | ---: | ---: |
| `--moe-cache-mib 2048` | 32K | 9.3 | 10.6 | 12.50 |
| `--moe-cache-mib 2048` | 128K | 9.5 | 10.6 | 14.19 |
| `--ubatch-size 4096 --batch-size 4096` | 128K | 11.7 | 9.2 | 15.28 |
| KV f16 | 40K | 11.9 | 9.1 | 11.03 |
| `GGML_VK_SUBALLOCATION_BLOCK_SIZE=4 GiB` | 40K | 11.1 | 8.9 | 10.64 |
| same, block size 4 GiB | 128K | 10.5 | 8.6 | 12.14 |

- The MoE cache loses. It needs pinned host experts, and this profile mmaps a 36.2 GB pack on
  31.1 GiB of RAM, so misses upload from pageable memory.
- KV type is not the step: f16 is no faster than q8_0 at 40K.
- The 4 GiB suballocation block that restores a 131K cliff on a 7900 XTX
  ([#27734](https://github.com/ggml-org/llama.cpp/issues/27734)) changes nothing here.
- Earlier: `n-cpu-moe` 24/28/32/41 at 128K gave 13.0/13.7/11.4/9.4, speculation off gave 13.0,
  and the ROCm Lemonade build was slower than Vulkan at 32K and 128K.

## Quality comes first

`--cache-type-v q4_0` measured 12.3 against 11.4 at 128K, and it is rejected: it is a KV
quantization change and the user does not want that quality cost for 8%. No setting here is
kept on a quality trade.

## Other machines

- RTX 4060 Ti 16 GB, CUDA, Qwen3.5-35B-A3B UD-Q4_K_L at 64K with `n-cpu-moe 11`: 40-60 tok/s,
  56.4 on a 1050-token generation
  ([post](https://www.reddit.com/r/LocalLLaMA/comments/1smlvni/qwen3535b_running_well_on_rtx4060_ti_16gb_at_60/)).
- R9700 32 GB, ROCm, Qwen4 UD-Q6_K_XL with MTP: 105.8 short, 71.3 at 124K, 67% kept
  ([benchmarks](https://github.com/kr4ckhe4d/local-llm-benchmarks)).
- Strix Halo 128 GB: llama.cpp 19 at 128K, Strata 47, Loom 82
  ([halogen issue](https://github.com/peonist-ai/halogen-flash-server/issues/296)).

## Next

The IQ4 test is running: Unsloth UD-IQ4_XS shard 1 (20.5 GB) with the existing Q8 PLE as
shard 2, since shard 2 of that pack is the same `per_layer_token_embd` tensor at IQ4_NL and the
Q8 table already on disk is better. Both declare 912 tensors, 911 plus the PLE.

Recommendation: Strata serves Qwen4 above 32K on this card. Keep llama.cpp at 32K until the
Vulkan sparse path improves.

Logs: `runs/state/logs/shared/qwen4-*` and `strata-*-bench.log`. Strata run folders:
`scripts/benchmarks/output/inference_engines/benchmark_strata_reference/unreviewed/2026-12-08/1796771863359380000`
and `1796772241279298100`.
