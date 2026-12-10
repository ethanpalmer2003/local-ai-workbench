# ASR selection rationale

The configured engines and models are owned by `launcher_config`. This page records why each option exists.
The measured comparison sits in [ASR comparison](ASR-COMPARISON.md), installs in
[ASR downloads](ASR-DOWNLOADS.md) and the engine wiring in [ASR implementation](ASR-IMPLEMENTATION.md).

Goal: English/French/Spanish conversation with Gemma E4B and Kokoro. Language
quality and runtime behavior are separate. Synthetic English checks do not rank
learner accents or multilingual accuracy.

## Runtime choices

| Runtime/profile | Decision | Reason and limit |
| --- | --- | --- |
| AudioCpp Vulkan + Nemotron 3.5 | Keep | True streaming with the shared ASR/Kokoro server and the best final latency. NeMo still produced earlier partials. |
| NeMo-Speech.cpp Vulkan + Nemotron | Keep alternative | Fastest first partial and lowest VRAM in the streaming screen, at the cost of the slowest final. Separate Kokoro server. |
| Parakeet.cpp CPU + Nemotron | Keep for GPU pressure | Paced streaming works off-GPU. About 1.1 GiB sampled RAM and optional pinned C API build. |
| Parakeet.cpp Vulkan + Nemotron | Disabled pending fix | Streaming crashes. Offline decoding still works. |
| whisper.cpp Vulkan/FA + turbo Q5 | Keep accuracy baseline | Multilingual automatic turns. Slower completed-turn decode. Learner/noisy quality may justify it. |
| Kobold embedded Whisper | Deprioritize | Same model as whisper.cpp, slower file screen, and no automatic practice turns: the page uploads a finished turn and shows no partials. |

## Other model choices

| Model/setup | Decision and reason |
| --- | --- |
| AudioCpp Cohere Transcribe 2B | Unranked: brief English resident check passes. Multilingual/noisy quality and resources unmeasured. |
| Cohere Transcribe 2.0 (AudioCpp Q8) | Default practice ASR since 2026-12-09. Resident medians on the first 3 FLEURS clips per language beat Qwen1.7B resident on every language (en 0.151 vs 0.258 s, es 0.183 vs 0.325, fr 0.194 vs 0.356, ja 0.275 vs 0.452) at similar or better pooled error. |
| Cohere Transcribe 2.0 Nano (AudioCpp Q8) | Screened 2026-12-09, same clips: matches 2.0 on en/es/fr, ja CER 2.3%. Resident medians 0.09-0.17 s by language, ahead of Qwen1.7B. Fast alternative to the 2.0 default. |
| Granite Speech 2B | Unranked: brief English resident check passes. Multilingual/noisy quality and resources unmeasured. |
| Qwen3-ASR 0.6B / speech.cpp | Keep: fast multilingual completed-turn option. Quality versus Nemotron ungraded. |
| Parakeet v3 0.6B | Keep: fast multilingual European-language comparator. Current practice path decodes completed VAD segments. |
| Gemma E4B audio | Lower priority: shares chat weights but is slow on the short screen. No incremental adapter. The 512-token budget stays: it loops on a short utterance rather than the 30 s stress clip, so that clip is recorded as failed instead of extending the limit. |
| Ming Audio Tiny | Lower priority: slow with expert offload. No incremental adapter or quality benefit shown. |
| Qwen3-ASR 1.7B | Conversation practice and TTS reference transcription: best multilingual accuracy on the pinned corpus. |
| Parakeet 110M | English-only reference. The Sherpa ASR weights were retired on 2026-11-08. |
| Handy | Dictation frontend, not a competing recognition model. Manual workflow checks remain. |

Promote alternatives only after matched learner recordings compare accuracy,
latency and resources. Separate CPU/GPU, loading, first partial and final text
label failures, unsupported languages and untested quality distinctly.

Evidence: Cohere/Granite brief checks (../../runs/tests/asr/shared/resident_compare/unreviewed/1793254500105109300/artifacts/report.json),
[capabilities](../../scripts/launchers/asr/CAPABILITIES.md),
[language coverage](../../scripts/config/notes/MODEL-LANGUAGES.md).
TTS framework selection is separate: AudioCpp is the choice ([overview](../../scripts/launchers/audiocpp/README.md)).
