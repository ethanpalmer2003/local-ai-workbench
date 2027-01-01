# Parakeet.cpp

- Windows CPU/Vulkan release installs: `frameworks/asr/parakeetcpp/{cpu,vulkan}/`.
- Initial download: official v0.6.1, advertised SHA256 verified. [Releases](https://github.com/mudler/parakeet.cpp/releases).
- Models: the Parakeet, Fluid Speech Pro and Silero VAD entries in the catalog, under `models/asr/parakeetcpp/`. [Parakeet source](https://huggingface.co/mudler/parakeet-cpp-gguf), [Fluid Speech Pro source](https://huggingface.co/FluidVoice-Labs/fluid-speech-pro-gguf).
- Profiles: default `v3` is multilingual 0.6B Q8, `fluid` is Fluid Speech Pro 0.6B Q8 (25 European languages, CC BY 4.0) and `nemotron` is Nemotron 3.5 Q8. All weights are downloaded. CPU/Vulkan share model files. Offline Silero segmentation is enabled.
- Offline Parakeet profiles (`v3`, `fluid`) auto-detect languages. their server does not accept a language field.

```text
<repo>/scripts/windows/update_frameworks.bat --only asr/parakeetcpp
<repo>/scripts/windows/models/download_models.bat --group asr --download
python -m src.launchers.speech.asr.parakeetcpp.transcribe --input <path-to-speech.wav>
python -m src.launchers.speech.asr.parakeetcpp.transcribe --profile v3 --input <path-to-speech.wav>
python -m src.launchers.speech.asr.parakeetcpp.transcribe --profile fluid --input <path-to-speech.wav>
python -m src.launchers.speech.asr.parakeetcpp.transcribe --profile nemotron --build cpu --stream --language en --input <path-to-speech.wav>
```

- CPU -> `--build cpu`. Default Vulkan -> `Vulkan0`. Settings: `PARAKEETCPP_ASR`, four threads.
- `--timestamps`, `--json`, `--no-vad`, `--model PATH`, `--vad-model PATH` provide explicit overrides.
- Updater tracks official stable assets without executing version checks. All three models have resident comparison adapters. v3, Fluid Speech Pro and CPU Nemotron practice gateways are available.
- CPU/Vulkan transcription, optional Silero segmentation and VAD-only checks pass on saved English speech. Fluid Speech Pro passes the Vulkan file CLI, shared file engine and resident HTTP on saved English speech. [Test status](../../../tests/notes/GENERATED-CAPABILITY-MATRIX.md). Upstream's older master-only VAD note is stale.
- [Nemotron CPU streaming practice](NEMOTRON-STREAMING.md) uses a separate pinned C API build. The practice default is AudioCpp Cohere Transcribe 2.0, not Nemotron.

## Installed Vulkan Nemotron streaming

- Installed Vulkan Nemotron streaming crashes with an access violation. CPU streaming passes. The shared file profile explicitly selects CPU for streaming, Vulkan for offline. Streaming disables offline VAD `--json` is incompatible with `--stream`. The CPU C API adapter also supports paced PCM with shared Silero turns.
- Later: multilingual/noisy accuracy, streaming latency and shared GPU resource comparisons.
- Upstream speed clips are demonstrations, not local performance results. [Deferred work](../../../../docs/TODO.md).
