# Verification status

Index only: one line per checked area. Run artifacts hold the measurements behind these lines.

- TTS framework selection is AudioCpp, decided by the user. Piper, Sherpa and Kobold embedded TTS stay as alternatives and further TTS comparisons are closed. This is a workflow decision, not a cross-model quality ranking. Sherpa ASR stays in scope.

- Language recognition defaults to Qwen3-ASR 1.7B through llama.cpp: lowest pooled error on every language over 80 pinned clips. Whisper Vulkan is the measured faster alternate and replaces AudioCpp Nemotron, which failed Japanese. Report (output/shared/framework_compare/unreviewed/1794123067862277200/artifacts/report.json).

- Four-arm comparison (practice, practice+Whisper, Lemonade, KoboldCpp) on the same Gemma weights and 80 clips: KoboldCpp starts fastest but streams in coarser chunks, so its time to first token is comparable and its chunk rate is not. Qwen3-ASR ranks first on all four languages. Report (output/shared/framework_compare/unreviewed/1794123067862277200/artifacts/report.json).

- KoboldCpp internal speech is English-only despite accepting the same Kokoro voice ids: its Kokoro GGUF carries English voice families only, so the Japanese sentence returned an empty WAV and the Spanish and French rows used a fallback voice. None of those rows may be ranked. Report (output/shared/framework_compare/unreviewed/1794123067862277200/artifacts/report.json).

- Pending work lives in [TODO](../../../notes/TODO.md). Path and type checks do not establish native runtime correctness.

- Freshness, last-run numbers and evidence: [capability matrix](GENERATED-CAPABILITY-MATRIX.md), regenerated with `python -m scripts.tools.reporting.capability_matrix`.

- Historical evidence and prior scope moved to [evidence](STATUS-EVIDENCE-INDEX.md).

- Current validation: 615 non-live regressions pass (routing, cleanup, drift boundaries, Silero/duplex). Types, structure, punctuation and size pass. [review index](../../../notes/reviews/README.md) owns review status.

- Report classification and execution-context rules: [test guide](../README.md).
