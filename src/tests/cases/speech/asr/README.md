# ASR checks

- Cross-framework inventory and comparison limits: [comparison runner](RUNNER.md).
- New file profiles/models: [commands](../../../../launchers/speech/asr/FILE-ENGINES.md) `scripts/windows/benchmarks/benchmark_asr_compare.bat` previews assets, `--run` explicitly opts into inference. Native validation remains pending approval.

- `whispercpp/`: Whisper profiles `llamacpp/`: Qwen profiles and Gemma boundary/response contracts.
- `parakeetcpp/parakeetcpp.py`: CPU/Vulkan transcription with/without Silero, plus VAD-only checks.
- Dedicated KoboldCpp ASR test coverage is deferred. Shared probes exercise standalone Whisper and Gemma.
- `shared/`: corpus preparation, metrics, multipart fixtures and cross-runtime/integration probes.
- Global updater/catalog contracts stay under `cases/shared/`.

```text
<repo>/scripts/windows/checks/test_model_free.bat
<repo>/scripts/windows/checks/test_live_backends.bat --only parakeet practice-whisper practice-qwen gemma
```

- Quick validation runs native probes sequentially on temporary ports, preserves logs and returns failure if any probe fails. Processes are task-owned. Existing native sessions are retained/refused.
- Optional selections cover images and the AudioCpp TTS cases. The default batch now runs only a brief Breeze comparison. Expect several minutes. Execution-context and long-run rules apply.
- Gemma unit checks cover empty/exactly-30/over-limit input, stereo resampling, malformed audio, response formats and invalid/truncated transcripts.
- Synthetic English clips establish compatibility and bounded timing. Fair multilingual/noisy/cold-versus-cached evaluation needs controlled inputs/settings.
- Output mirrors source via `CasePaths`. [test status](../../../notes/STATUS-INDEX.md), [test rules](../../../README.md), [storage rule](../../../../README.md#storage).
