# Upstream issues and local patches

Index only: one symptom and the local response per entry, with the component guide owning the fix.

Symptom entries record what this machine saw, not confirmed upstream defects. Each names the local
response that followed. Split by whether a local build is involved.

## No rebuild

| Upstream | Symptom on this machine | Local response | Owner |
| --- | --- | --- | --- |
| KoboldCpp Lite | Speech arrives whole, so audio cannot play while the reply generates | Proxy patches the Lite page at request time. Two reviewable variants, no pull request | [patch guide](../scripts/launchers/koboldcpp/patches/README.md), [proxies](../scripts/launchers/PROXIES.md) |
| llama.cpp web UI | No workspace speech panel in the local UI build | Two patches add the panel in a local UI directory | [UI patches](../scripts/launchers/llamacpp/speech-ui/README.md) |
| llama.cpp Vulkan | Froze on the fourth 256-token generation on the build before b12363 | No recurrence in six 512-token generations at 16k and 32k on b12363. The request budget stays as the guard | [builds](../scripts/config/llamacpp/BUILDS.md) |
| llama.cpp Vulkan b12421 | The embedding server exits with `0xC0000005` (access violation) four inputs into the first multi-text `/v1/embeddings` request. Single-text requests run 400 times clean, and ROCm b1377 serves the batches | Embedding checks run against the ROCm build with `HIP_VISIBLE_DEVICES=0` and `--no-server`. Matches the open [PR #32044](https://github.com/ggml-org/llama.cpp/pull/32044) fixing an out-of-bounds read from an MTP hidden-state width ([#32036](https://github.com/ggml-org/llama.cpp/issues/32036)). v1.0.0 (b12359) served the batch normally, and b12590 is clean again (24 texts, 2026-11-20), so the fault was fixed upstream between b12422 and b12590 | [similarity](../scripts/review/SIMILARITY.md) |
| llama.cpp Vulkan b12422, prefill | The 27B server exits with `0xC0000005` during a 3.7K-token re-prefill after shorter requests succeeded, and it does so with speculation off as well: `swift15-nospec` really sends `--spec-type none` and still exits at the same point. Reported upstream as Vulkan MTP instability where the server "survives one or two shorter prompts, then crashes on a longer" ([#23769](https://github.com/ggml-org/llama.cpp/issues/23769)) and as a `draft-mtp` prefill device-lost ([turboquant #185](https://github.com/TheTom/llama-cpp-turboquant/issues/185)), neither of which explains a run without the drafter | The same 27B runs both tasks on ROCm, so the pair is measured there. The Vulkan arm runs the screened `vulkan-1.1.0` pin, which is clean on both failures, and the rolling install was archived so there is nothing newer to retest until its catalog entry is applied again | [builds](../scripts/config/llamacpp/BUILDS.md) |
| Strata 0.1.60 | The engine's test start failed so the updater kept 0.1.59, while control reached 0.1.60, which then exits before serving: its image encoder child cannot start (`WinError 5`, `vision.exe` is empty in the native config) | The framework updater checks Strata and never installs it. Benchmarks pass a vision-free config until the app realigns the parts | [configuration](../scripts/config/strata/README.md) |
| llama.cpp ROCm (Lemonade release) | b1373 and b1375 die while building the context with `ROCm error: unspecified launch failure`, `current device: -1`, when the Ryzen iGPU is visible as a second ROCm device. B1372 tolerated it | The build entry hides the iGPU (`HIP_VISIBLE_DEVICES=0`), which loads and decodes at 51-56 tok/s `--device ROCm0` alone does not help | [tuning](../scripts/config/llamacpp/TUNING.md) |
| Parakeet.cpp | Vulkan streaming crashes here | Streaming disabled. The CPU adapter carries paced capture. Retest after a build change | [guide](../scripts/launchers/asr/PARAKEET.md) |
| NeMo-Speech.cpp | Startup exits here with `GGML_ASSERT(ne1 == ne11) failed` in the CPU graph while Vulkan reports a rnnt head | Candidate engine only. Practice uses Qwen3-ASR | [evaluation](asr/ASR-EVALUATION.md) |
| Loom 0.3.0 (`ROCm/hrx-system`) | `loom-run --list_devices=amdgpu` lists no device. `loom-serve` refuses short URIs with `NOT_FOUND; no AMD endpoint matches` (`driver.c:844`), while `amdf-info --device=rdna://1 --activate` reports `Activation: OK` on the RX 7800 XT but publishes no queue families | Candidate engine only, tracked as `loom/sdk`, `loom/serve`, `loom/tools`. Weights and package load, so device admission is the first fault. Nothing filed yet. Nearest reports [#3610](https://github.com/ROCm/hrx-system/issues/3610) and [#3543](https://github.com/ROCm/hrx-system/issues/3543). Console scripts need `PYTHONPATH` at `frameworks/loom/sdk`. `loom-fetch` needs `--cache data/huggingface/hub`. Same-GGUF baseline on llama.cpp Vulkan: 472 tok/s median over five 128-token runs | [catalog](../scripts/download/frameworks/PLATFORMS.md), [TODO](TODO.md) |
| Lemonade Server | Loading `qwen4-35b-a3b` returns 500 `llama-server failed to start` and its backend never reports ready. The catalog checkpoint is the Strata pack directory, not a GGUF file | Qwen4 stays on the direct llama.cpp launchers. Lemonade serves single-file GGUF models normally, loaded at 32768 only with `ctx_size` on the load request | [deferred](../scripts/config/shared/deferred.yaml), [Lemonade launcher](../scripts/launchers/lemonade_server.py) |
| AudioCpp Nemotron | Japanese streaming closes or resets despite `ja-JP` | Candidate engine only. Practice uses another backend. Retest after a build change | [evaluation](asr/ASR-EVALUATION.md) |
| ComfyUI requirements | Plain `torch` would replace the ROCm build | Updater filters torch before installing | vendor updater |
| ComfyUI custom node fetch | A large node repository stops mid-transfer: `RPC failed; curl 18`, `early EOF`, `fetch-pack: invalid index-pack output`, so the update does not land | Rerun the updater: the retry on 2026-11-15 landed commit `14281222` and all three tracked nodes. It runs attached now and reports a failure as `CHECK FAILED`. A shallow clone or a larger `http.postBuffer` is the fallback | [bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat) |
| rocm-sdk wheels | A DLL moves between packages. Some targets lack MIOpen/rocBLAS | Installer copies the DLL. Launch skips absent paths | vendor installer, [bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat) |
| Triton with INT8-Fast-ROCM | The backend crashes the server with that node | Backend stays off | [bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat) |
| ROCm torch | Invalid kernel file error on one device | `HIP_VISIBLE_DEVICES` escape hatch stays commented | [bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat) |
| sageattention wheel | Rebuilt wheels keep one version, so pip skips them | Updater force-reinstalls | vendor updater |

The ComfyUI install self-updates and is never edited locally. See its
[configuration](../scripts/config/comfyui/README.md). Partner and API nodes stay off as policy.

## Rebuild, implemented

| Upstream | Symptom on this machine | Local response | Owner |
| --- | --- | --- | --- |
| Avalon | `close()` in `ggml/src/ggml-cuda/moe-cache.cu` does not compile with MSVC | One local commit, replayed with `pull --rebase --autostash`. A pulled commit still needs a build | [maintenance](../scripts/download/frameworks/UPDATES-COMPONENTS.md) |

## Rebuild, deferred

| Upstream | Symptom on this machine | Why deferred |
| --- | --- | --- |
| HRX llama.cpp | Decode, bounds, MSVC and kernel issues on this Windows stack `hrx-info` also reports `amdgpu: 0 devices` while HIP's `hipInfo` lists the same RX 7800 XT, so the device gap is in HRX's Windows runtime path | Patches exist, but upstream changes too fast to keep re-merging. Windows validation is on upstream's roadmap rather than done ([llama.cpp #27219](https://github.com/ggml-org/llama.cpp/discussions/27219)), so the IQ3_XXS analysis and latest-source build wait with it ([limits](../scripts/config/llamacpp/HRX.md)) |
| Lemonade Kokoro | Recipe maps French and Japanese wrongly although its espeak data ships both | Needs a corrected recipe in its own config. No rebuild planned, revisit with one |
| KoboldCpp Kokoro | Empty Japanese WAV, English fallback elsewhere: the build embeds one phonemizer | Needs a build embedding another phonemizer. Revisit with one |

Rules that keep this honest:

- A fix that needs no rebuild lives beside its component as a patch, proxy or config, never as an edited vendor tree.
- A rebuild fix is either an implemented local commit or a deferred entry above, which names the reason and what would revisit it.
- A postable report is drafted outside the tracked tree. Posting needs an explicit instruction.
