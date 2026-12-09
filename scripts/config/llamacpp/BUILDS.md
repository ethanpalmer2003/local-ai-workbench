# llama.cpp builds and their faults

Installed tags change with `update_frameworks`. A fault here is what this machine saw on that tag, not a claim
about the commit. Tuning lives in [TUNING.md](TUNING.md). Symptoms: [upstream](../../../notes/UPSTREAM-INDEX.md).

| Build | Symptom | Response | Source |
| --- | --- | --- | --- |
| Vulkan b12590 (2026-11-20) | Clean on both faults: a 24-text `/v1/embeddings` request returns 200 with 24 vectors, and the 27B server takes a short prompt and then a 3.7K-token re-prefill without exiting | Now the default (`vulkan`). The regression was fixed after b12422 | |
| Vulkan rolling b13081 (2026-12-08) | Clean on retest 2026-12-09: a 24-text `/v1/embeddings` request against EmbeddingGemma returns 24 vectors (dim 768), with a single request beside it also passing | No override. `vulkan-1.1.0` stays the one fallback if a later rolling build regresses | [similarity](../../review/SIMILARITY.md) |
| Vulkan b12421, b12422 (2026-11-15) | A multi-text `/v1/embeddings` request exits with `0xC0000005` (access violation) four inputs in, on both tags. Single-text requests of the same strings run 400 times, and generation is untested against them | The embedding server ran ROCm instead. [similarity](../../review/SIMILARITY.md) | |
| Vulkan b12422, prefill | The 27B server exits with `0xC0000005` while re-prefilling a 3,707-token prompt, after `memory_seq_rm [0, end)` and with no error line of its own. Reproduced at 32K and at the profile's own context, and with speculation off (`swift15-nospec` sends `--spec-type none` and still exits at the same point), so the Pi client sees only `502 Backend request failed`. Turning flash attention off is not testable here: `swift15-nofa` exits 1 at startup | The 27B arm could not be benchmarked on these tags. It ran both tasks on ROCm instead. The access violation is the same status the batched embedding request returns, so suspect one Vulkan memory fault in the build rather than two | [coding benchmark](../../benchmarks/coding_agents/README.md) |
| Vulkan 1.1.0 (b12774, 2026-11-26) | Clean on both faults on 2026-11-27: a 24-text `/v1/embeddings` request returned 200 with 24 vectors, and the 27B took a short prompt then a 4,276-token re-prefill at 522.9 tok/s without exiting | Now the fallback | [release](https://github.com/ggml-org/llama.cpp/releases/tag/v1.1.0) |
| Vulkan b12363 (2026-11-13) | No fault seen in six 512-token generations at 16k and 32k. The build before it froze on the fourth 256-token generation | Request budget stays the guard. [draft](../../../notes/reviews/LLAMACPP-VULKAN-2026-11-09.md) | |
| ROCm b1377 (2026-11-15) | Aborts during device fit in `common_fit_params` while the Ryzen iGPU is visible | `HIP_VISIBLE_DEVICES=0`, which the [`rocm-lemonade` build selection](../../launchers/launcher_config.py) and the embedding settings both apply | |
| ROCm b1373, b1375 | Same abort with `ROCm error: unspecified launch failure`, `current device: -1` | Same escape hatch. B1372 tolerated the iGPU. [note](../../../notes/reviews/ROCM-DRIVER-TIMEOUT-2026-11-13.md) | |

Selection: the rolling `vulkan` build is the default `LLAMACPP_CODING_BUILD` and `LLAMACPP_EMBEDDINGS_BUILD`
override it per use. The version banner is not the selector: the rolling build and the `vulkan-1.1.0` pin both
print the same 1.1.x banner, so name a build by its build number and commit (rolling build 13081, commit
`553923ee5` on 2026-12-08. Pin build 12774, commit `171527522`).

Fallback: exactly one, the screened `vulkan-1.1.0`. `$env:LLAMACPP_DEFAULT_BUILD = 'vulkan-1.1.0'` pins it for
one session. The older `vulkan-1.0.0` bracket was removed on 2026-12-03 once the 1.1.0 pin became the fallback
its historical ranking row stays as dated evidence, but the build is no longer installed or selectable.

The RDNA-boosts builds are parked: both lost to the plain Vulkan default on the 27B pair (2026-11-20).
ROCm took 32.6 s and 100.2 s against 21.2 s and 51.0 s. The same patches on Vulkan were mixed, 30.4 s
against 21.7 s and 50.7 s against 60.1 s. Their checkouts sit in trash (2.1 GiB)
`bat/build_frameworks.bat --build --only rdna` recreates them, and the ids stay selectable, refusing with a
repair hint until then.

Both faults here needed a batched request, so a one-prompt screen says nothing about them. The nearest upstream
report is
[ggml-org/llama.cpp#12836](https://github.com/ggml-org/llama.cpp/issues/12836) with
[#17912](https://github.com/ggml-org/llama.cpp/pull/17912) closing it: a `-b` > `-ub` assert, not this silent
access violation.

