# Verification status

Index only: one line per checked area. Run artifacts hold the measurements behind these lines.

- TTS framework selection is AudioCpp. Piper, Sherpa and Kobold embedded TTS stay alternatives, and further comparisons are closed. Sherpa ASR stays in scope.

- Language recognition selection follows the [defaults map](../../config/README.md#defaults-and-overlay). Whisper Vulkan is the measured faster alternate. Report (output/shared/framework_compare/unreviewed/1794123067862277200/artifacts/report.json).

- Four-arm comparison on 80 clips: KoboldCpp starts fastest but streams coarser chunks, so chunk rate is not comparable. Qwen3-ASR ranks first on all languages. Report (output/shared/framework_compare/unreviewed/1794123067862277200/artifacts/report.json).

- KoboldCpp internal speech is English-only despite accepting Kokoro voice ids. Its Japanese row returned empty WAV, so those rows may not be ranked. Report (output/shared/framework_compare/unreviewed/1794123067862277200/artifacts/report.json).

- Pending work lives in [TODO](../../../notes/TODO.md). Path and type checks do not establish native runtime correctness.

- Freshness, last-run numbers and evidence: [capability matrix](GENERATED-CAPABILITY-MATRIX.md), regenerated with `python -m scripts.tools.reporting.capability_matrix`.

- Historical evidence and prior scope moved to [evidence](STATUS-EVIDENCE-INDEX.md).

- Current validation: 615 non-live regressions pass (routing, cleanup, drift boundaries, Silero/duplex). Types, structure, punctuation and size pass. [review index](../../../notes/REVIEWS.md) covers review status.

- Report classification and execution-context rules: [test guide](../README.md).
