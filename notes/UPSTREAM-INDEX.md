# Upstream issues and local patches

Index only: one symptom and the local response per entry, with the component guide owning the fix.

Symptom entries record what this machine saw, not confirmed upstream defects. Each names the local
response that followed. Split by whether a local build is involved.

## No rebuild

| Upstream | Symptom on this machine | Local response | Owner |
| --- | --- | --- | --- |
| KoboldCpp Lite | Speech arrives whole, so audio cannot play while the reply generates | Proxy patches the Lite page at request time. Two reviewable variants, no pull request | [patch guide](../scripts/launchers/koboldcpp/patches/README.md), [proxies](../scripts/launchers/PROXIES.md) |
| llama.cpp web UI | No workspace speech panel in the local UI build | Two patches add the panel in a local UI directory | [UI patches](../scripts/launchers/llamacpp/speech-ui/README.md) |
| llama.cpp ROCm (Lemonade release) | Context build dies with `ROCm error: unspecified launch failure`, `current device: -1`, when the Ryzen iGPU is visible as a second ROCm device | The build entry hides the iGPU (`HIP_VISIBLE_DEVICES=0`). `--device ROCm0` alone does not help | [tuning](../scripts/config/llamacpp/TUNING.md) |
| Parakeet.cpp | Vulkan streaming crashes here | Streaming disabled. The CPU adapter carries paced capture. Retest after a build change | [guide](../scripts/launchers/asr/PARAKEET.md) |
| NeMo-Speech.cpp | Startup exits here with `GGML_ASSERT(ne1 == ne11) failed` in the CPU graph while Vulkan reports a rnnt head | Candidate engine only. Practice uses Qwen3-ASR | [evaluation](asr/ASR-EVALUATION.md) |
| Lemonade Server | Loading `qwen4-35b-a3b` returns 500 `llama-server failed to start` and its backend never reports ready. The catalog checkpoint is the Strata pack directory, not a GGUF file | Qwen4 stays on the direct llama.cpp launchers. Lemonade serves single-file GGUF models normally, loaded at 32768 only with `ctx_size` on the load request | [deferred](../scripts/config/shared/deferred.yaml), [Lemonade launcher](../scripts/launchers/lemonade_server.py) |
| AudioCpp Nemotron | Japanese streaming closes or resets despite `ja-JP` | Candidate engine only. Practice uses another backend. Retest after a build change | [evaluation](asr/ASR-EVALUATION.md) |
| ComfyUI requirements | Plain `torch` would replace the ROCm build | Updater filters torch before installing | vendor updater |
| ComfyUI custom node fetch | A large node repository stops mid-transfer: `RPC failed; curl 18`, `early EOF`, `fetch-pack: invalid index-pack output`, so the update does not land | Rerun the updater. It runs attached now and reports a failure as `CHECK FAILED`. A shallow clone or a larger `http.postBuffer` is the fallback | [bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat) |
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
| Lemonade Kokoro | Recipe maps French and Japanese wrongly although its espeak data ships both | Needs a corrected recipe in its own config. No rebuild planned, revisit with one |
| KoboldCpp Kokoro | Empty Japanese WAV, English fallback elsewhere: the build embeds one phonemizer | Needs a build embedding another phonemizer. Revisit with one |

Rules that keep this honest:

- A fix that needs no rebuild lives beside its component as a patch, proxy or config, never as an edited vendor tree.
- A rebuild fix is either an implemented local commit or a deferred entry above, which names the reason and what would revisit it.
- A postable report is drafted outside the tracked tree. Posting needs an explicit instruction.
