# Upstream issues and local patches

Index only: one symptom and the local response per entry, with the component guide owning the fix.

Symptom entries record what this machine saw, not confirmed upstream defects. Each names the local
response that followed. Grouped by fix status. Tested on names the version first observed, or undated
when none was recorded.

- Split by whether a tracked local change resolves the symptom without disabling the feature.
- Fixed locally splits in two: real fixes patch or proxy the upstream code itself, while installer
  and updater guards prevent the symptom in local tooling.
- No local fix means the feature stays disabled, the response is a procedural rerun, a build fix
  covers only part of the symptom, or the entry waits on upstream.

## Fixed locally

### Real fixes

| Upstream | Tested on | Symptom on this machine | Local response | Owner |
| --- | --- | --- | --- | --- |
| KoboldCpp Lite | 1.125.1, 2026-11-25 | Speech arrives whole, so audio cannot play while the reply generates | Proxy patches the Lite page at request time. Two reviewable variants, no pull request | [patch guide](../scripts/launchers/koboldcpp/patches/README.md), [proxies](../scripts/launchers/PROXIES.md) |
| ComfyUI Gemma4 tokenizer | 2026-12-10 | CLIPLoaderGGUFDynamicVRAM fails on the LTX clip: `tokenizer_json` arrives as an I16 quantized tensor, so `.tolist()` is unsupported and I16 dequantize is unimplemented | Installed `gemma4.py` unwraps the quantized storage as uint8-cast bytes. Reapply after a ComfyUI update | [configuration](../scripts/config/comfyui/README.md) |

### Installer and updater guards

| Upstream | Tested on | Symptom on this machine | Local response | Owner |
| --- | --- | --- | --- | --- |
| ComfyUI requirements | 2026-12-09 static | Plain `torch` would replace the ROCm build | Updater filters torch before installing | vendor updater |
| rocm-sdk wheels | 2026-12-09 SDK 10.2 | A DLL moves between packages. Some targets lack MIOpen/rocBLAS | Installer copies the DLL. Launch skips absent paths | vendor installer, [bootstrap](../bat/windows/browser/comfyui/comfyui_bootstrap.bat) |
| sageattention wheel | 2026-12-09 static | Rebuilt wheels keep one version, so pip skips them | Updater force-reinstalls | vendor updater |

The ComfyUI install self-updates. The tokenizer patch above is the one local edit, reapplied after updates. See its
[configuration](../scripts/config/comfyui/README.md). Partner and API nodes stay off as policy.

## No local fix

| Upstream | Tested on | Symptom on this machine | Local response | Owner |
| --- | --- | --- | --- | --- |
| Parakeet.cpp | 0.6.1, 2026-12-09 | Vulkan streaming crashes here | Streaming disabled. The CPU adapter carries paced capture. Retest after a build change | [guide](../scripts/launchers/speech/asr/PARAKEET.md) |
| Lemonade Kokoro | 2026-12-09 reproduced | Recipe maps French and Japanese wrongly although its espeak data ships both | Needs a corrected recipe in its own config. No rebuild planned, revisit with one | Lemonade config |
| KoboldCpp Kokoro | 2026-11-08 status report | Empty Japanese WAV, English fallback elsewhere: the build embeds one phonemizer | Needs a build embedding another phonemizer. Revisit with one | KoboldCpp build |
| ComfyUI custom node fetch | 2026-11-15 retry | A large node repository stops mid-transfer: `RPC failed; curl 18`, `early EOF`, `fetch-pack: invalid index-pack output`, so the update does not land | Rerun the updater. It runs attached now and reports a failure as `CHECK FAILED`. A shallow clone or a larger `http.postBuffer` is the fallback | [bootstrap](../bat/windows/browser/comfyui/comfyui_bootstrap.bat) |
| unsloth MiniMax-H3 GGUF text encoder | 2026-12-20, Q2_K_M, ComfyUI-GGUF `81f3654` | `qwen3vl_32b_minimax_h3-Q2_K_M.gguf` has no GGUF metadata (`general.architecture` absent), so the ComfyUI-GGUF text loader rejects it as incompatible. Same report in unsloth discussion #10. city96 PR #480 covers metadata-less DiT detection only | Removed the unsloth encoder to trash. Use the realrebelai `qwen3vl-32B-MiniMax-H3-Q4_K_M.gguf`, which declares `qwen3vl` | [configuration](../scripts/config/comfyui/README.md) |
| ROCm torch | torch 2.13.0+rocm10.1, 2026-12-09 basic ops clean | Invalid kernel file error on one device | `HIP_VISIBLE_DEVICES` escape hatch stays commented | [bootstrap](../bat/windows/browser/comfyui/comfyui_bootstrap.bat) |
| HRX (hrx-system llama.cpp fork) | sources e405e153 / bef4039, 2026-12-10, built | Builds end to end with four registry fixes. Discovery sees `amdgpu: 0` and `rdna: 0`, and `rdna://1` returns `NOT_FOUND`. Nothing installed | Parked. A local rebuild cannot clear a runtime-path gap. File only on instruction, or retest when upstream Windows validation lands. Linux uses the prebuilt tarball route instead | [HRX limits](../scripts/config/llamacpp/windows/HRX.md) |
| Loom | 0.3.0, 2026-12-10 | Two faults. `rdna://1` has 0 queue families, so device listing is empty and serving dies `NOT_FOUND`. The cached Qwen2.5 port separately fails `LOWERING/045` template matching | Parked. File both faults only on instruction, then retest after a Loom update | [engine roster](../scripts/config/shared/inference_engines.yaml) |
| opencode-decisions plugin | pin 37de07c, 2026-12-23 | The `judge` tool declares structured Code Mode output but always returns a `content` string, so every Code Mode call fails output validation | Judge tool unused. The direct System One endpoint answers the same questions. Retest after a plugin update | [project config](../.opencode/opencode.jsonc) |

Rules that keep this honest:

- A fix that needs no rebuild lives beside its component as a patch, proxy or config, never as an edited vendor tree.
- A postable report is drafted outside the tracked tree. Posting needs an explicit instruction.
