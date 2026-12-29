# Verification status

Index only: one line per checked area. Run artifacts hold the measurements behind these lines.

- TTS framework selection is AudioCpp. Piper, Sherpa and Kobold embedded TTS stay alternatives, and further comparisons are closed. Sherpa ASR stays in scope.

- Language recognition selection follows the [defaults map](../../config/README.md#defaults-and-overlay). Whisper Vulkan is the measured faster alternate. Report (output/shared/framework_compare/unreviewed/1794123067862277200/artifacts/report.json).

- Four-arm comparison on 80 clips: KoboldCpp starts fastest but streams coarser chunks, so chunk rate is not comparable. Qwen3-ASR ranks first on all languages. Report (output/shared/framework_compare/unreviewed/1794123067862277200/artifacts/report.json).

- KoboldCpp internal speech is English-only despite accepting Kokoro voice ids. Its Japanese row returned empty WAV, so those rows may not be ranked. Report (output/shared/framework_compare/unreviewed/1794123067862277200/artifacts/report.json).

- Pending work lives in [TODO](../../../notes/TODO.md). Path and type checks do not establish native runtime correctness.

- Freshness, last-run numbers and evidence: [capability matrix](GENERATED-CAPABILITY-MATRIX.md), regenerated with `python -m scripts.tools.reporting.capability_matrix`.

- Historical evidence and prior scope: [historical evidence](#historical-evidence).

- Current validation: 615 non-live regressions pass (routing, cleanup, drift boundaries, Silero/duplex). Types, structure, punctuation and size pass. [review index](../../../notes/REVIEWS.md) covers review status.

- Report classification and execution-context rules: [test guide](../README.md).

## Historical evidence

Index only: historical scope and the record behind it.

| Prior scope | Evidence / limit |
| --- | --- |
| ASR | Whisper ABBA synthetic screen and Qwen API integration passed before later refactors. Gemma audio worked on both runtimes including 30 seconds. [ASR guide](../../launchers/speech/asr/README.md) |
| Language-practice refactor | Whisper/Qwen API/chat, Gemma, Parakeet v3/VAD pass. Browser microphone and playback pending. [Current evidence](STATUS-INDEX.md) |
| Strata profile | Qwen4-35B-A3B at 128K is the delivered default. [Tuning](../../config/strata/TUNING.md) |
| Coding harnesses | Supplied low-difficulty tasks passed across compared clients. Timings do not establish a universal ranking. [Guide](../../benchmarks/coding_agent/README.md) |
| llama.cpp tuning | Short MTP/ngram/context screens support scoped choices. [Rationale](../../config/llamacpp/TUNING.md) |
| Audio/sd.cpp | Native Kokoro/images pass. Brief Breeze/Ming on Vulkan/ROCm pass. Ming HTML cloning/streaming/browser smoke passes. [Current evidence](STATUS-INDEX.md) |
| ComfyUI | Prior smoke/settings/tile screens have partial/scaling/quality limits. [Procedure](../../benchmarks/media_inputs/comfyui/README.md) |
| HRX | Custom Windows runtime/operator/tensor/token checks passed at recorded versions. Broader native coverage pending. [Evidence](../../config/llamacpp/windows/HRX.md) |

- Selected historical evidence is retained. Superseded probe/model/harness outputs were retired to trash (manifest included). Existing verified labels describe their recorded scope/version only.
