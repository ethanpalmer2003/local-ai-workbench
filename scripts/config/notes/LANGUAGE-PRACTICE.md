# Language practice

- Chat: Gemma 4 E4B IQ4_XS. Default ASR: AudioCpp Qwen3-ASR 1.7B (`audiocpp-qwen3`), which streams partial captions through the Silero turns. The shared transcription gateway defaults to Cohere Transcribe 2.0 for one-shot files and voice-reference transcripts. Default TTS: Supertonic 3, voice `F1`, no cloning. These follow the `LANGUAGE_PRACTICE` profile in [launcher_profiles.py](../launcher_profiles.py) and `ASR_SERVICE` in [launcher_speech.py](../launcher_speech.py).
- Why llama.cpp serves Qwen3-ASR: it answers one request 1.8x faster, and AudioCpp is the only one of the two that emits text before the utterance ends.
- Language lists put the target languages first (`en`, `es`, `fr`, `ja`, `de`) and keep the model's own order after them. The pinned corpus covers the first four. German has only live synthesis checks.
- Canonical commands, implementations and limits: [ASR guide](../../launchers/asr/README.md).
- Shared weights: Gemma main/projector under `models/llm/multilingual_models`. ASR-specific weights under `models/asr/<framework>`. Kokoro packages under `models/audiocpp`.

## Qwen3-ASR alternative through llama.cpp

- `QWEN3_ASR` uses Q8_0 main/projector through the shared Vulkan llama.cpp install. Named Qwen batches exist for both chat consumers.
- Prior two-clip API integration passed. It was clean English, not multilingual quality evidence. Saved run (../../runs/tests/probes/language_practice_whisper/unreviewed/1793082524839352700/artifacts/report.json).

## Current standalone Whisper experiments

- Build/update explicitly with `bat/update_frameworks.bat --only asr/whispercpp/vulkan-build`. Add `--check-only` to report revisions.
- Requires Visual Studio C++ Build Tools, CMake, Ninja and `VULKAN_SDK`. No CPU Whisper package selected.
- Installs: `frameworks/asr/whispercpp/{vulkan-build,vulkan}`. Legacy community Vulkan remains disabled/retained for comparison.
- Model: the whisper.cpp turbo entry in the catalog. The smaller entries trade accuracy for speed.

## Whisper embedded versus installed standalone

- Existing runner: `scripts.benchmarks.asr.whisper_embedded_compare`. Current FA and legacy variants use identical weights.
- Kobold's embedded implementation has separate hardcoded settings. General LLM FA/thread switches do not configure its Whisper decoder.

## Initial Whisper results 2026-10-26

- Prior ABBA screen: matching clean synthetic transcripts, 32 requests. Results (../runs/tests/probes/whisper_embedded_compare/unreviewed/1793071343555664800/artifacts/report.json).
- Current FA sample: about 875 MiB loaded, 922 MiB sampled peak. Budget approximately 1 GiB. Sampled, model-specific, not a general cap.

## Benchmarks

- Kokoro is parked: no speech engine selects it and Supertonic is the practice voice.
- External AudioCpp speech uses portable eSpeak at `frameworks/audiocpp/additions/espeak-ng` `AUDIOCPP_SPEECH` owns its profile.
- Gemma audio worked in both runtimes before refactoring, including 30-second clips. Reasoning/KV/cache conditions were not matched for a fair speed ranking.
- [Coding checkpoint/deferred validation](../../../notes/asr/ASR-IMPLEMENTATION.md). No automatic tests/benchmarks. Preserve existing sessions and execution-context evidence.
