# Nemotron streaming practice

- AudioCpp Vulkan is the Nemotron streaming option.
- It uses the shared Silero controller: threshold 0.5, 700 ms silence, 300 ms pre-roll and
  16 kHz mono PCM16.
- It pairs with Gemma E4B in llama.cpp or Kobold and AudioCpp Supertonic TTS.
- The AudioCpp runtime uses its compatible Nemotron 3.5 Q8 conversion.

## No streaming option silently

- No streaming option silently falls back to offline decoding.

| Engine option | Settings | Transport |
| --- | --- | --- |
| `audiocpp-nemotron` | `AUDIOCPP_VAD`, port 8894 | Chunked PCM/SSE. One AudioCpp ASR/TTS server |

Start Practice: Language from the workbench Practice: Language tab, select `audiocpp-nemotron` on the
Test: Full stack tab, then press **Start listening**.

Physical microphone/acoustic echo, multilingual accuracy and interruption remain unverified.
Practice pauses recognition during tutor generation/playback.
