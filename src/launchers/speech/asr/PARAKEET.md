# Parakeet.cpp

- Windows CPU/Vulkan release installs: `frameworks/asr/parakeetcpp/{cpu,vulkan}/`. Linux release builds install under the same framework path.
- Initial download: official v0.6.1, advertised SHA256 verified. [Releases](https://github.com/mudler/parakeet.cpp/releases).
- Models: the Parakeet, Fluid Speech Pro and Silero VAD entries in the catalog, under `models/asr/parakeetcpp/`.
  [Parakeet source](https://huggingface.co/mudler/parakeet-cpp-gguf),
  [Fluid Speech Pro source](https://huggingface.co/FluidVoice-Labs/fluid-speech-pro-gguf).
- Profiles: default `v3` is multilingual 0.6B Q8, and `fluid` is Fluid Speech Pro 0.6B Q8
  (25 European languages, CC BY 4.0). Both weights are downloaded. CPU/Vulkan share model files.
  Offline Silero segmentation is enabled.
- Offline Parakeet profiles (`v3`, `fluid`) auto-detect languages. Their server does not accept a
  language field.

```text
update_frameworks.bat/.sh --only asr/parakeetcpp
download_models.bat/.sh --group asr --download
python -m src.launchers.speech.asr.parakeetcpp.transcribe --input <path-to-speech.wav>
python -m src.launchers.speech.asr.parakeetcpp.transcribe --profile v3 --input <path-to-speech.wav>
python -m src.launchers.speech.asr.parakeetcpp.transcribe --profile fluid --input <path-to-speech.wav>
```

- CPU -> `--build cpu`. Default Vulkan -> `Vulkan0`. Settings: `PARAKEETCPP_ASR`, four threads.
- `--timestamps`, `--json`, `--no-vad`, `--model PATH`, `--vad-model PATH` provide explicit overrides.
- Updater tracks official stable assets without executing version checks. Both models have resident
  comparison adapters and practice gateways.
- CPU/Vulkan transcription, optional Silero segmentation and VAD-only checks pass on saved English speech.
  Fluid Speech Pro passes the Vulkan file CLI, shared file engine and resident HTTP on saved English speech.
  [Test status](../../../tests/notes/GENERATED-CAPABILITY-MATRIX.md). Upstream's older master-only VAD note
  is stale.
- The practice default is AudioCpp Cohere Transcribe 2.0. [Deferred work](../../../../docs/TODO.md).
