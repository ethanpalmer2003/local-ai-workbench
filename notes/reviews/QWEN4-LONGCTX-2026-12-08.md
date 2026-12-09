# Qwen4 long context, 2026-12-08

The fault is the K-quant, not the card or the engine. Swapping the main shard for Unsloth's
UD-IQ4_XS takes llama.cpp from 22.6 to 45.7 tok/s at 32K and from 34.2 to 69.1 at 128K in
Strata, flat across context. That matches the one published report on the same GPU, which
measures RDNA3 K-quant kernels at about 3x the cost of the IQ ones.

Same GGUF stage on both engines: Unsloth UD-Q4_K_XL plus the Q8_0 PLE shard, 31 GB RAM, one
48-token probe unless noted. Strata used `--kv int8`, `--spec 2`, `--expert-cache auto`,
`--vram-reserve-mib 512`.

| Engine and quant | 32K | 128K | 256K |
| --- | ---: | ---: | ---: |
| llama.cpp Vulkan b13081, Q4_K_XL, `n-cpu-moe 20` | 22.6 | 17.4 | - |
| llama.cpp Vulkan b13081, Q4_K_XL, `n-cpu-moe 32` | 24.3 | 11.4 | 11.6 |
| llama.cpp Vulkan b13081, IQ4_XS, `n-cpu-moe 20` | 45.7 | 45.6 | - |
| Strata 0.2.28 q4-lite, Q4_K_XL | 39.7* | 34.2 | 31.8 |
| Strata 0.2.28 q4-lite, IQ4_XS | 70.4 | 69.1 | - |

`*` Strata 32K from the [PLE review](QWEN4-PLE-2026-12-04.md).

## The quant is the cost

The closest published machine is the same card: **RX 7800 XT 16 GB, llama.cpp ROCm built for
gfx1101, 128K always-on**
([post](https://sergiiob.dev/posts/rx7800-xt-llama-cpp-benchmarks-moe-context/)). Its measured
finding is that K-quants lose to IQ quants by about 3x on RDNA3, because the gfx1101 IQ
decompression kernels are the optimized ones: Q3_K_L 16.8 against UD-IQ3_XXS 52.6 tok/s on a
23B MoE. Its daily 128K model is an IQ3_XXS 35B-A3B.

Our own A/B, same probe, same PLE, only the main shard changed:

| `n-cpu-moe 20` | Decode | Prefill |
| --- | ---: | ---: |
| Q4_K_XL 32K | 22.6 | 24.8 |
| IQ4_XS 32K | 45.7 | 60.6 |
| Q4_K_XL 128K | 17.4 | 15.9 |
| IQ4_XS 128K | 45.6 | 57.6 |

## The 32768 step belongs to the K-quant

| Context | Q4, moe 32 | Q4, moe 20 | IQ4, moe 20 |
| --- | ---: | ---: | ---: |
| 32768 | 24.3 | 22.6 | 45.7 |
| 33024 | 10.8 | 16.7 | 45.5 |
| 65536 | 10.8 | - | 45.4 |
| 131072 | 11.4 | 17.4 | 45.6 |

The step is 2.2x at `n-cpu-moe 32`, 1.35x at `n-cpu-moe 20`, and absent on IQ4. 32768 is also
the documented point where llama.cpp enables sparse flash attention for Qwen4
([PR #28770](https://github.com/ggml-org/llama.cpp/pull/28770)), and on CUDA that path cost
1.6x until a kernel fix ([#29281](https://github.com/ggml-org/llama.cpp/issues/29281)). But an
IQ quant at the same contexts shows no step, so the sparse path alone does not explain it and
is not claimed as the cause. What holds is narrower: the K-quant degrades above 32768, most at
the fit that leaves the least VRAM, and the IQ quant does not.

## Settings tried on 2026-12-08, all on Q4_K_XL at `n-cpu-moe 32`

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
- KV type is not the cause: f16 is no faster than q8_0 at 40K.
- The 4 GiB suballocation block that restores a 131K cliff on a 7900 XTX
  ([#27734](https://github.com/ggml-org/llama.cpp/issues/27734)) changes nothing here.
- Earlier: `n-cpu-moe` 24/28/32/41 at 128K gave 13.0/13.7/11.4/9.4, speculation off gave 13.0,
  and the ROCm Lemonade build was slower than Vulkan at 32K and 128K.

## Quality comes first

`--cache-type-v q4_0` measured 12.3 against 11.4 at 128K and is rejected: a KV quantization
change is not worth 8%. IQ4_XS at 4.25 bpw against Q4_K_XL at 4.5 counts as close for this
test.

## Other machines

- RTX 4060 Ti 16 GB, CUDA, Qwen3.5-35B-A3B UD-Q4_K_L at 64K: 40-60 tok/s
  ([post](https://www.reddit.com/r/LocalLLaMA/comments/1smlvni/qwen3535b_running_well_on_rtx4060_ti_16gb_at_60/)).
- R9700 32 GB, ROCm, Qwen4 UD-Q6_K_XL with MTP: 105.8 short, 71.3 at 124K, 67% kept
  ([benchmarks](https://github.com/kr4ckhe4d/local-llm-benchmarks)).

## Strata on the same quant

Strata can run IQ4_XS. `tools/iq_pack.py` keeps i-quant experts in GGUF form,
`tools/qwen4_split_gguf.py` documents IQ4_XS slices as byte-exact (not a re-quantization), and
`strata-q4-lite.exe` carries the IQ4_XS type. The pack `qwen4-35b-a3b-iq4xs` was built from
the Unsloth shard with `--compat-bf16` and reuses the Q8 PLE and the existing MTP drafter.

| Strata, same harness | 32K | 128K | Prefill |
| --- | ---: | ---: | ---: |
| Q4_K_XL, `--vram-reserve-mib 512` | 39.7 | 34.2 | 255 |
| IQ4_XS, `--vram-reserve-mib 512` at 32K, 1024 at 128K | 70.4 | 69.1 | 537 |

At 128K with a 512 MiB reserve the engine filled the expert cache to 0 MiB free and then
failed at startup with `strata serve: verify: stream create failed`. The IQ4 experts are
smaller, so the auto cache takes more slots. A 1024 MiB reserve fixes it. It is a startup-fit
change, not a pack problem.

Logs: `runs/state/logs/shared/qwen4-*` and `strata-*-bench.log`. Pack build:
`runs/state/temp/strata-iq4-{split,pack}.log`.
