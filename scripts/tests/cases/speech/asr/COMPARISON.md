# ASR comparison

High-ranking group: [selection](../../../../config/speech/asr/leaderboard_group.json).
Use `--group leaderboard-high-ranking --resources --language en --run --repeats 3 --clips 2`
with the resident runner. All four candidates remain visible, including missing
assets/runtime failures. Isolated resources do not establish LLM/TTS coexistence
capacity. Publisher RTFx remains separate from local speed.

- [Streaming/VAD groups](../../../../launchers/speech/asr/CAPABILITIES.md).
- ASR coexistence tests use the practice TTS or another lightweight multilingual voice, not Breeze/heavier speech models. Isolated ASR measurements remain labeled separately.

The [resident runner](../../../../benchmarks/speech/asr/asr_resident_compare.py) uses the domain-neutral
[benchmark lifecycle](../../../../benchmarks/README.md). Startup/loading, first inference,
warmup and cleanup are separate from measured requests. Unknown phase splits stay
unknown. No estimated loading cost is subtracted.

```text
<repo>/bat/windows/benchmarks/benchmark_asr_compare.bat
<repo>/bat/windows/benchmarks/benchmark_asr_compare.bat --run --repeats 2 --clips 2
python -m scripts.benchmarks.speech.asr.coverage
```

Preview does not start native code. The default engine set is every configured resident profile in the
[generated engine inventory](../../../../launchers/speech/asr/GENERATED-ASR-ENGINES.md#coverage-and-capabilities) .
Qwen3-ASR is measured once per framework, and llama.cpp keeps serving it. Cohere has a saved check on two
synthetic English clips, three repeats each. This does not establish multilingual or noisy quality.


## engines selects a subset

`--engines` selects a subset and `--budget` bounds the whole inference sequence. The default corpus is saved
synthetic English Kokoro audio from the retained comparison runs the Kokoro TTS arm produced before it was
parked. `--corpus` accepts the shared JSON manifest. Inputs are prepared before timing. Response transfer and
JSON parsing are included.

Reports retain commands, model SHA256, corpus references, actual execution context, Unicode WER/CER, failures,
lifecycle phases and request summaries. Missing assets or failures remain visible. Servers are task-owned and
occupied ports are refused.

The [coverage ledger](../../../../benchmarks/speech/asr/coverage.py) explicitly lists every current ASR option,
including missing resident adapters and unsupported alternatives. New file profiles automatically
appear as unreviewed. Do not interpret a coverage entry as a completed test. Real microphone pacing,
first-partial latency and multilingual/noisy accuracy remain separate checks.


## Gemma audio uses the

[Gemma audio](../../../../benchmarks/speech/asr/gemma_audio_compare.py) uses the same lifecycle with the llama.cpp
runtime. This is not a complete quality or speed ranking.

The old cold CLI runner and leaderboard were archived under `<repo>/trash/benchmark-cleanup-2026-10-28/`. Functional transcript parsing remains in `file_diagnostic.py`.
Its process-inclusive results are [historical evidence](../../../../../notes/asr/ASR-COMPARISON.md),
not resident latency. Existing resource/smoke probes remain useful functional checks.

Initial resident validation: all eleven adapters passed one clip and one measured request on 2026-10-28, in
bounded subsets. This verifies persistent operation, not quality or reliable comparative speed. Evidence
(../../output/asr/shared/resident_compare/unreviewed/1793214073218879900/artifacts/report.json).

- Default measurement, 2026-12-20.
- Qwen3-ASR 1.7B resident head-to-head on two English FLEURS clips (en-0 12.64 s, en-1 5.88 s), two
  repeats each: llama.cpp p50 0.150 s against AudioCpp p50 0.264 s.
- Transcripts and WER were identical on every sample (en-0 WER 0.176, en-1 WER 0.063, both arms).
- llama.cpp keeps the one-shot transcription default on speed, matching the earlier 0.184 s against
  0.333 s screen.
- Protected evidence, run 1797812824435866700 under
  `data/benchmarks/speech/asr/asr_resident_compare/windows-16gb/unreviewed/2026-12-20/1797812824435866700/artifacts/report.json`.


### Default check, same day

Default check, same day and clips. Cohere Transcribe 2.0 on AudioCpp (the ASR default) against
llama.cpp Qwen3-ASR 1.7B: Cohere p50 0.122 s against Qwen p50 0.140 s. Cohere matched Qwen on en-0
(WER 0.176 both) and beat it on en-1 (WER 0.0 against 0.063). The default holds on speed and accuracy.
Protected evidence, run 1797813081770746700 in the same folder.

- Cohere Transcribe 2.0, same day and FLEURS clips: llama.cpp b13559 (Q8_0 model plus Q8_0 audio
  projector) against AudioCpp Q8_0.
- Two repeats each, with resources: AudioCpp p50 0.108 s against llama.cpp p50 0.171 s.
- Transcripts matched (en-0 WER 0.176 both, en-1 WER 0.0 both).
- Process VRAM peak was 2,358.6 MiB load against 2,438.6 MiB request for AudioCpp, and 2,623.9 MiB
  load against 2,630.1 MiB request for llama.cpp.
- The 0.1 s persistent process counter sampled startup, warmup and resident requests.

## Protected evidence, run 1797814585382641900

- Protected evidence, run 1797814585382641900 under
  `data/benchmarks/speech/asr/asr_resident_compare/windows-16gb/unreviewed/2026-12-20/1797814585382641900/artifacts/report.json`.

Additional three-profile checks pass. All resident comparisons use complete clips. Nemotron's CPU
streaming-file check is separate from its Vulkan offline HTTP timing.
