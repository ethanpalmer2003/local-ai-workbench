# Language practice

- Practice selections follow the `LANGUAGE_PRACTICE` profile in [launcher_profiles.py](../launcher_profiles.py), `ASR_SERVICE` in [launcher_speech.py](../launcher_speech.py) and the AudioCpp model defaults in [server.json](../speech/both/audiocpp/server.json). Active values and their owners: [defaults map](../README.md#defaults-and-overlay).
- Why llama.cpp serves Qwen3-ASR: it answers one request 1.8x faster, and AudioCpp is the only one of the two that emits text before the utterance ends.
- Language lists put the target languages first (`en`, `es`, `fr`, `ja`, `de`) and keep the model's own order after them. The language corpus covers the first four. German has only live synthesis checks.
- Canonical commands, implementations and limits: [ASR guide](../../launchers/speech/asr/README.md).
- Shared weights: Gemma main/projector under `models/llm/multilingual_models`. ASR-specific weights under `models/asr/<framework>`. AudioCpp weights under `models/audiocpp`.

## Qwen3-ASR alternative through llama.cpp

- `QWEN3_ASR` uses Q8_0 main/projector through the shared Vulkan llama.cpp install. Named Qwen batches exist for both chat consumers.
- Prior two-clip API integration passed. It was clean English, not multilingual quality evidence. Saved run (../../runs/tests/probes/language_practice_whisper/unreviewed/1793082524839352700/artifacts/report.json).

## Current standalone Whisper experiments

- Build/update explicitly with `bat/windows/update_frameworks.bat --only asr/whispercpp/vulkan-build`. Add `--check-only` to report revisions.
- Requires Visual Studio C++ Build Tools, CMake, Ninja and `VULKAN_SDK`. No CPU Whisper package selected.
- Install: `frameworks/asr/whispercpp/vulkan-build`.
- Model: the whisper.cpp turbo entry in the catalog. The smaller entries trade accuracy for speed.

## Initial Whisper results 2026-10-26

- Current FA sample: about 875 MiB loaded, 922 MiB sampled peak. Budget approximately 1 GiB. Sampled, model-specific, not a general cap.

## Benchmarks

- Kokoro is parked: no speech engine selects it and Supertonic is the practice voice.
- External AudioCpp speech uses portable eSpeak at `frameworks/audiocpp/additions/espeak-ng` `AUDIOCPP_SPEECH` covers its profile.
- Gemma audio worked in both runtimes before refactoring, including 30-second clips. Reasoning/KV/cache conditions were not matched for a fair speed ranking.
- [Coding checkpoint/deferred validation](../../../notes/asr/ASR-IMPLEMENTATION.md). No automatic tests/benchmarks. Preserve existing sessions and execution-context evidence.
