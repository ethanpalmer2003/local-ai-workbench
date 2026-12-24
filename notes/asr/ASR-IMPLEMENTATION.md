# ASR checkpoint

Current implementation summary. [test status](../../scripts/tests/notes/STATUS-INDEX.md) covers validation evidence.

## Implemented

- Common ASR API/upload parsing and practice UI. AudioCpp Cohere Transcribe 2.0 with shared Silero turns is default.
- Framework adapters in `launchers/asr/{whispercpp,llamacpp,parakeetcpp}`. Shared request/HTTP helpers under `asr/shared`.
- Both chat consumers offer automatic turns with AudioCpp/NeMo Vulkan Nemotron, Parakeet CPU Nemotron, speech.cpp Qwen 0.6B, Whisper turbo and Parakeet v3. Manual Gemma/Qwen 1.7B alternatives remain available. Gemma can share one chat/audio model per runtime. Separate Gemma-ASR plus Kobold chat loads two instances.
- Gemma audio: strict prompted transcription on prepared audio. Its format limits are owned by [the launcher limits](../../scripts/launchers/speech/asr/README-LANGUAGES-API-LIMITS.md).
- Parakeet file CLI plus CPU/Vulkan release updater. v3 resident gateway uses the shared Silero controller.

### Canonical model/install/test paths and

- Canonical model/install/test paths and concise docs guard follow the [folder rules](../../.agents/rules/FOLDERS.md). Shared corpus/metrics are independent of backend probes.

Pending evaluation work is owned by the [TODO](../TODO.md). Selection rationale and
known model limits are in the [ASR evaluation](ASR-EVALUATION.md). [Commands/options](../../scripts/launchers/speech/asr/README.md)
and [test layout](../../scripts/tests/cases/speech/asr/README.md) remain the procedure references.
