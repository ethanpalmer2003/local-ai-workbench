# Conversation workload scenarios

Scenario, matrix and measurement contract for the deployment layouts in [MULTIUSE.md](MULTIUSE.md).

## Three workload scenarios

1. Sequential resident turn: ASR -> Gemma -> TTS. Keep all models loaded.
2. Pipelined reply: start TTS on a stable text chunk while Gemma continues generating.
3. Interruption: feed ASR while TTS is generating/playing, optionally with Gemma
   still generating. Detect the new turn and cancel queued/generated speech.

**10 layouts x 3 scenarios = 30 cells**, per fixed model/voice/language configuration.
The 21 tracked ASR options/16 configured resident profiles are a separate model/runtime inventory,
not another multiplier for this first deployment screen.

Start with the validated one-AudioCpp arrangement on both chat runtimes:
two layouts/six cells. Other layouts are conditional alternatives, not a mandatory grid.
Keep the practice TTS fixed for ASR tests.

Record startup/loading separately, first partial, final-after-speech, first usable
LLM text, first audible TTS, cancellation delay, underruns and RAM/VRAM. Compare
idle residency with real overlapping work. Physical playback/microphone tests
also require echo handling. Paced files cannot establish acoustic echo cancellation.

## VRAM budget per stack

Adapter total is 16176 MiB by DXGI (measured 2026-12-10). The Windows/desktop baseline is already spent at
entry (925 MiB dedicated used idle, 2026-12-10, and 2279 MiB baseline in the stack run below), so resident parts
plus baseline must leave the 1024 MiB entry floor in `scripts/shared/resources.py` still free. Weights below
are disk sizes measured 2026-12-10. Resident figures are measured only for the older character combo.

| part | size |
|---|---|
| Character public stack (tracked default, no ASR): Gemma E4B IQ4_XS 4.39 GiB + Breeze Q4_0 3.53 GiB weights | about 10-11 GiB with baseline and KV (estimate, no resident run yet) |
| Character overlay stack (personal 12B LLM + Breeze, ASR off now): measured 2026-10-29 with embedded Whisper then on (run `1794446249040548000`), idle 11070 MiB | about 10.2-10.5 GiB derived without Whisper |
| Same overlay combo plus image generation, measured peak then | 14144 MiB, about 13.6 GiB derived without Whisper |
| Practice tracked default (weights): Gemma E4B 4.39 GiB + Qwen3-ASR (AudioCpp) 2.3 GiB + Supertonic 0.42 GiB | about 9-11 GiB with baseline and KV |
| Practice headroom for a heavier LLM | about 5 GiB resident (E4B at Q8 fits. A 27B-class model or Qwen4-35B, 15.7 GiB buffer alone, does not coexist resident) |

[Streaming/VAD groups](CAPABILITIES.md),
[shared GPU policy](../../config/notes/SHARED-GPU.md), [pending work](../../../notes/TODO.md).
