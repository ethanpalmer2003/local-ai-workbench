# Verification evidence

Index only: historical scope and the record behind it. Current status is one page up.

Historical evidence and prior per-area scope. Current status lives in [STATUS](STATUS-INDEX.md).

| Prior scope | Evidence / limit |
| --- | --- |
| ASR | Whisper ABBA synthetic screen and Qwen API integration passed before later refactors. Gemma audio worked on both runtimes including 30 seconds. [Checkpoint](../../../notes/asr/ASR-IMPLEMENTATION.md) |
| Language-practice refactor | Whisper/Qwen API/chat, Gemma, Parakeet v3/VAD pass. Browser microphone and playback pending. [Current evidence](STATUS-INDEX.md) |
| Strata profile | Inkling 2 Mini at 32K loaded and answered a 2026-12-04 probe. Long tasks unmeasured. [Tuning](../../config/strata/TUNING.md) |
| Coding harnesses | Supplied low-difficulty tasks passed across compared clients. Timings do not establish a universal ranking. [Guide](../../benchmarks/coding_agent/README.md) |
| llama.cpp tuning | Short MTP/ngram/context screens support scoped choices. [Rationale](../../config/llamacpp/TUNING.md) |
| Audio/sd.cpp | Native Kokoro/images pass. Brief Breeze/Ming on Vulkan/ROCm pass. Ming HTML cloning/streaming/browser smoke passes. [Current evidence](STATUS-INDEX.md) |
| ComfyUI | Prior smoke/settings/tile screens have partial/scaling/quality limits. [Procedure](../../benchmarks/media_inputs/comfyui/README.md) |
| HRX | Custom Windows runtime/operator/tensor/token checks passed at recorded versions. Broader native coverage pending. [Evidence](../../config/llamacpp/windows/HRX.md) |

- Selected historical evidence is retained. Superseded probe/model/harness outputs were retired to trash (manifest included). Existing verified labels describe their recorded scope/version only.
