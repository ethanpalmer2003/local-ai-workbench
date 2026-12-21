# ASR and language practice

- [Speech workspace](PRACTICE-WORKSPACE.md) covers routes, conversation and measurements. [interactive speech-model selection](PRACTICE-MODELS.md) covers ASR framework/model and TTS model choice.

- [Picks and reasons](../../../../notes/asr/ASR-EVALUATION.md). [language lists/counts](../../../config/notes/MODEL-LANGUAGES.md).
- [Generated ASR engine inventory](GENERATED-ASR-ENGINES.md) lists startup choices, file profiles and coverage. [Capability notes](CAPABILITIES-NOTES.md) own terminology and pacing status.
- [Capabilities](CAPABILITIES.md), [file engines](FILE-ENGINES.md), [Nemotron streaming](NEMOTRON-STREAMING.md) and [Parakeet setup](PARAKEET.md) cover detailed profiles and commands.
- [Multi-use layouts](MULTIUSE.md): shared Gemma, multiple AudioCpp/llama.cpp servers, concurrency limits and staged test matrix. Its [workload scenarios](MULTIUSE-SCENARIOS.md) own the measurement contract.

- `ASR_SERVICE` owns shared gateway selection/port. External ASR works with either chat consumer.
- Engine-specific installs/models use `speech/asr/<engine>/`. Shared llama.cpp ASR models live in `speech/asr/<model>/` with `speech/asr/llamacpp/...` labels. Shared Gemma weights and chat runtimes remain single assets.
- `shared/streaming/turns.py` owns VAD/pre-roll `segment_stream.py` adapts resident completed-turn decoders. Native startup uses `launchers/shared/services/native.py` `llamacpp/llama_audio.py` owns the shared llama.cpp audio-server command and startup.

## Launch

```text
<repo>/bat/windows/browser/launch_language_kobold.bat
```

Speech practice starts from the workbench Services tab (hosted in the workbench process). Its test UI is the
Tests row, not a standalone launcher.

- Select any recognizer on the Full stack test tab using the [generated inventory](GENERATED-ASR-ENGINES.md#startup-choices). The practice TTS stays Vulkan. The practice page and `ASR_SERVICE` both default to Cohere Transcribe 2.0 (`audiocpp-cohere2` resident profile).
- Direct llama.cpp Gemma can share one server for chat/audio.
- Common `/practice` page: automatic microphone turns with the default backend, WAV upload, transcript editing, Gemma chat and Supertonic playback. `--practice-ui` selects it for Kobold.
- External API, language options and service limits: [ASR language options, external API and limits](README-LANGUAGES-API-LIMITS.md).
- [Test organization](../../../tests/cases/speech/asr/README.md), [implementation and deferred work](../../../../notes/asr/ASR-IMPLEMENTATION.md). No new inference/testing authorized by this guide.
