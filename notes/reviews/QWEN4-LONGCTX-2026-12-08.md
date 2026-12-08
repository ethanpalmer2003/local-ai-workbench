# Qwen4 long context, 2026-12-08

On the 16 GB RX 7800 XT, Strata holds 31.8-34.2 tok/s at 128K-256K. llama.cpp Vulkan halves
by 40K and stays near 11, which makes it unusable for Qwen4 above 32K here.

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

- Vulkan at `n-cpu-moe 32` by context: 32K 24.3, 40K 12.7, 48K 10.8, 64K 10.8, 96K 11.4,
  128K 11.4, 256K 11.6, 400K 9.7. The step is between 32K and 40K, not a gradual decline.
- At fixed 128K: `n-cpu-moe 24` 13.0, `28` 13.7, `32` 11.4, `41` 9.4. Expert placement moves
  a few tok/s. Context moves it 2x.
- MTP was on for both engines. Turning it off at 128K gives 13.0 and frees 1.3 GiB, so the
  drafter is not the cause.
- The ROCm Lemonade build is slower than Vulkan at both 32K and 128K on this card, so a
  backend switch is not the fix here.

Reports from other machines, all with more memory:

- llama.cpp ROCm on a 128 GB Strix Halo: 19 tok/s at 128K, 13.7 at 256K
  ([halogen issue](https://github.com/peonist-ai/halogen-flash-server/issues/296)).
- Strata 0.2.28 on that box: 47 tok/s at 128K. Loom on that box: 82 tok/s at 128K.
- R9700 32 GB, ROCm: 71 tok/s at 124K against 106 short
  ([benchmarks](https://github.com/kr4ckhe4d/local-llm-benchmarks)).
- Upstream Qwen3-Next performance work ([#17822](https://github.com/ggml-org/llama.cpp/issues/17822),
  [#17996](https://github.com/ggml-org/llama.cpp/pull/17996),
  [#18683](https://github.com/ggml-org/llama.cpp/pull/18683)) and the sparse indexer
  ([#21149](https://github.com/ggml-org/llama.cpp/pull/21149),
  [#24231](https://github.com/ggml-org/llama.cpp/pull/24231),
  [#25917](https://github.com/ggml-org/llama.cpp/pull/25917)) are still changing.

Tried and measured: Vulkan against ROCm, speculation off, `n-cpu-moe` 24-41, and context from
32K to 704K. Not tried: `--moe-cache-mib`, a newer Vulkan build, and q4 KV.

Recommendation: Strata serves Qwen4 above 32K on this card. Keep llama.cpp at 32K until the
upstream sparse-attention path improves.

Logs: `runs/state/logs/shared/qwen4-*` and `strata-*-bench.log`. Strata run folders:
`scripts/benchmarks/output/inference_engines/benchmark_strata_reference/unreviewed/2026-12-08/1796771863359380000`
and `1796772241279298100`.
