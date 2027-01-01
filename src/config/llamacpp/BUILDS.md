# llama.cpp build faults

Build selection and update behavior live in [launcher_base.py](../launcher_base.py) and
[UPDATES.md](../../download/frameworks/UPDATES.md). Tags change with `update_frameworks`. Each row
records what this machine saw on that tag, not a claim about the current default. Tuning lives in
[TUNING.md](TUNING.md). Other symptoms: [upstream](../../../docs/UPSTREAM-INDEX.md).

| Build | Symptom | Response at the time | Source |
| --- | --- | --- | --- |
| Vulkan b12590 (2026-11-20) | Clean on the embedding fault: a 24-text `/v1/embeddings` request returns 200 with 24 vectors | Default when recorded. The regression was fixed after b12422 | |
| Vulkan b12421, b12422 (2026-11-15) | A multi-text `/v1/embeddings` request exits with `0xC0000005` (access violation) four inputs in, on both tags. Single-text requests of the same strings run 400 times, and generation is untested against them | The embedding server ran ROCm instead. [similarity](../../review/TOOLS.md#duplicate-screen) | |
| Vulkan 1.2.0 (b13368, 2026-12-16) | Stable tag with no binaries. Its release names the official nightly build b13368. Unscreened here on the embedding fault | Installed as the `vulkan-stable` fallback | [release](https://github.com/ggml-org/llama.cpp/releases/tag/v1.2.0) |
| Vulkan 1.1.0 (b12774, 2026-11-26) | Clean on the embedding fault on 2026-11-27: a 24-text `/v1/embeddings` request returned 200 with 24 vectors | Retired versioned fallback, replaced by `vulkan-stable` | [release](https://github.com/ggml-org/llama.cpp/releases/tag/v1.1.0) |
| Vulkan b12363 (2026-11-13) | No fault seen in six 512-token generations at 16k and 32k. The build before it froze on the fourth 256-token generation | Request budget stayed the guard. | |
| ROCm b1377 (2026-11-15) | Aborts during device fit in `common_fit_params` while the Ryzen iGPU is visible | `HIP_VISIBLE_DEVICES=0`, applied by the [`rocm-lemonade` build selection](../launcher_base.py) and embedding settings | |
| ROCm b1373, b1375 | Same abort with `ROCm error: unspecified launch failure`, `current device: -1` | Same escape hatch. B1372 tolerated the iGPU. | |
| ROCm b13142 (2026-12-09) | Clean with the Ryzen iGPU visible and no `HIP_VISIBLE_DEVICES`: Gemma-4 E4B loads at 512 context and generates | No escape hatch on this tag | |

Both faults needed a batched request, so a one-prompt screen says nothing about them. The nearest
upstream report is [ggml-org/llama.cpp#12836](https://github.com/ggml-org/llama.cpp/issues/12836) with
[#17912](https://github.com/ggml-org/llama.cpp/pull/17912) closing it: a `-b` > `-ub` assert, not this
silent access violation.
