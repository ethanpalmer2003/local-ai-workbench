# ASR selection rationale

The configured engines and models are owned by `launcher_profiles` and `launcher_speech`. This page records why each option exists.
The comparison runner and limits are in [ASR comparison runner](../../scripts/tests/cases/speech/asr/RUNNER.md), installs and models in
[ASR file engines](../../scripts/launchers/speech/asr/FILE-ENGINES.md) and the engine wiring in [ASR launcher guide](../../scripts/launchers/speech/asr/README.md).

Goal: English/French/Spanish conversation with Gemma E4B and Supertonic. Language
quality and runtime behavior are separate. Synthetic English checks do not rank
learner accents or multilingual accuracy.

## Runtime choices

| Runtime/profile | Decision | Reason and limit |
| --- | --- | --- |
| AudioCpp Vulkan + Nemotron 3.5 | Keep | True streaming with the shared ASR/TTS server and the best final latency. NeMo still produced earlier partials. |
| NeMo-Speech.cpp Vulkan + Nemotron | Keep alternative | Fastest first partial and lowest VRAM in the streaming screen, at the cost of the slowest final. Separate TTS server. |
| Parakeet.cpp CPU + Nemotron | Keep for GPU pressure | Paced streaming works off-GPU. About 1.1 GiB sampled RAM and optional pinned C API build. |
| Parakeet.cpp Vulkan + Nemotron | Disabled pending fix | Streaming crashes. Offline decoding still works. |
| whisper.cpp Vulkan/FA + turbo Q5 | Keep accuracy baseline | Multilingual automatic turns. Slower completed-turn decode. Learner/noisy quality may justify it. |

## Other model choices

| Model/setup | Decision and reason |
| --- | --- |
| Cohere Transcribe 2.0 (AudioCpp Q8) | Default practice ASR since 2026-12-09. Full pinned corpus 2026-12-10 (20 clips per language en/es/fr/ja, 2 repeats, FLEURS revision 70bb2e84). Pooled WER/CER: en 2.4/1.8%, es 2.1/0.5%, fr 4.4/1.6%, ja CER 3.8%. Japanese WER 46% is word-segmentation bound, so CER is the comparable rate. Resident p50 0.16-0.24 s by language. The earlier 3-clip screen beat Qwen1.7B resident on every language at similar or better pooled error. |
| Qwen3-ASR 0.6B / speech.cpp | Keep: fast multilingual completed-turn option. Quality versus Nemotron ungraded. |
| Parakeet v3 0.6B | Keep: fast multilingual European-language comparator. Current practice path decodes completed VAD segments. |
| Gemma E4B audio | Lower priority: shares chat weights but is slow on the short screen. No incremental adapter. The 512-token budget stays: it loops on a short utterance rather than the 30 s stress clip, so that clip is recorded as failed instead of extending the limit. |
| Qwen3-ASR 1.7B | Conversation practice and TTS reference transcription: best multilingual accuracy on the language corpus. |

Promote alternatives only after matched learner recordings compare accuracy,
latency and resources. Separate CPU/GPU, loading, first partial and final text
label failures, unsupported languages and untested quality distinctly.

Evidence: Cohere resident check
(../../runs/tests/asr/shared/resident_compare/unreviewed/1793254500105109300/artifacts/report.json),
[capabilities](../../scripts/launchers/speech/asr/CAPABILITIES.md) ,
[language coverage](../../scripts/config/notes/GENERATED-LANGUAGE-MATRIX.md) . TTS framework selection is separate:
AudioCpp is the choice ([overview](../../scripts/launchers/speech/both/audiocpp/README.md)).
