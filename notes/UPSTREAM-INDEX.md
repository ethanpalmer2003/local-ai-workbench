# Upstream issues and local patches

Index only: one symptom and the local response per entry, with the component guide owning the fix.

Symptom entries record what this machine saw, not confirmed upstream defects. Each names the local
response that followed. Grouped by kind. Tested on names the version first observed, or undated
when none was recorded.

## No rebuild

### Speech and voice

| Upstream | Tested on | Symptom on this machine | Local response | Owner |
| --- | --- | --- | --- | --- |
| KoboldCpp Lite | 1.125.1, 2026-11-25 | Speech arrives whole, so audio cannot play while the reply generates | Proxy patches the Lite page at request time. Two reviewable variants, no pull request | [patch guide](../scripts/launchers/koboldcpp/patches/README.md), [proxies](../scripts/launchers/PROXIES.md) |
| Parakeet.cpp | undated | Vulkan streaming crashes here | Streaming disabled. The CPU adapter carries paced capture. Retest after a build change | [guide](../scripts/launchers/asr/PARAKEET.md) |
| NeMo-Speech.cpp | undated | Startup exits here with `GGML_ASSERT(ne1 == ne11) failed` in the CPU graph while Vulkan reports a rnnt head | Candidate engine only. Practice uses Qwen3-ASR | [evaluation](asr/ASR-EVALUATION.md) |
| AudioCpp Nemotron | undated | Japanese streaming closes or resets despite `ja-JP` | Candidate engine only. Practice uses another backend. Retest after a build change | [evaluation](asr/ASR-EVALUATION.md) |
| Lemonade Kokoro | undated | Recipe maps French and Japanese wrongly although its espeak data ships both | Needs a corrected recipe in its own config. No rebuild planned, revisit with one | Lemonade config |
| KoboldCpp Kokoro | undated | Empty Japanese WAV, English fallback elsewhere: the build embeds one phonemizer | Needs a build embedding another phonemizer. Revisit with one | KoboldCpp build |

### Serving and models

| Upstream | Tested on | Symptom on this machine | Local response | Owner |
| --- | --- | --- | --- | --- |
| llama.cpp web UI | 2026-12-09 static | No workspace speech panel in the local UI build | Two patches add the panel in a local UI directory | [UI patches](../scripts/launchers/llamacpp/speech-ui/README.md) |
| Lemonade Server | 2026-12-09 static | Loading `qwen4-35b-a3b` returns 500 `llama-server failed to start` and its backend never reports ready. The catalog checkpoint is the Strata pack directory, not a GGUF file | Qwen4 stays on the direct llama.cpp launchers. Lemonade serves single-file GGUF models normally, loaded at 32768 only with `ctx_size` on the load request | [deferred](../scripts/config/shared/deferred.yaml), [Lemonade launcher](../scripts/launchers/lemonade_server.py) |

### Installers and the ROCm stack

| Upstream | Tested on | Symptom on this machine | Local response | Owner |
| --- | --- | --- | --- | --- |
| ComfyUI requirements | 2026-12-09 static | Plain `torch` would replace the ROCm build | Updater filters torch before installing | vendor updater |
| ComfyUI custom node fetch | 2026-11-15 retry | A large node repository stops mid-transfer: `RPC failed; curl 18`, `early EOF`, `fetch-pack: invalid index-pack output`, so the update does not land | Rerun the updater. It runs attached now and reports a failure as `CHECK FAILED`. A shallow clone or a larger `http.postBuffer` is the fallback | [bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat) |
| rocm-sdk wheels | 2026-12-09 SDK 10.2 | A DLL moves between packages. Some targets lack MIOpen/rocBLAS | Installer copies the DLL. Launch skips absent paths | vendor installer, [bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat) |
| Triton with INT8-Fast-ROCM | undated | The backend crashes the server with that node | Backend stays off | [bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat) |
| ROCm torch | undated | Invalid kernel file error on one device | `HIP_VISIBLE_DEVICES` escape hatch stays commented | [bootstrap](../bat/browser/comfyui/comfyui_bootstrap.bat) |
| sageattention wheel | 2026-12-09 static | Rebuilt wheels keep one version, so pip skips them | Updater force-reinstalls | vendor updater |

The ComfyUI install self-updates and is never edited locally. See its
[configuration](../scripts/config/comfyui/README.md). Partner and API nodes stay off as policy.

Rules that keep this honest:

- A fix that needs no rebuild lives beside its component as a patch, proxy or config, never as an edited vendor tree.
- A postable report is drafted outside the tracked tree. Posting needs an explicit instruction.
