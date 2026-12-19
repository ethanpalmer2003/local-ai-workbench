# ASR benchmarks

Resident-speech measurements. Each runner starts the servers it needs, records provenance and
writes the shared report shape. The comparison table and its caveats live in
[MODEL-COMPARISONS](../../MODEL-COMPARISONS.md).

- `asr_resident_compare.py` warms every configured resident ASR profile and times one clip.
- `gemma_audio_compare.py` checks the llama.cpp Gemma audio path on saved clips.
- `audiocpp_drama3_offload.py` isolates AudioCpp speech while Drama3 holds VRAM.
- Measurement contract: [benchmark harness](../../shared/benchmark.py). Profile list:
  [ASR capabilities](../../../launchers/speech/asr/CAPABILITIES.md).
