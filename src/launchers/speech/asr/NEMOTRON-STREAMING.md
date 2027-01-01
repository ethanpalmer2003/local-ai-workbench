# Nemotron streaming practice

- AudioCpp Vulkan remains the default Nemotron option.
- Two alternatives use the same shared Silero controller: threshold 0.5, 700 ms silence, 300 ms
  pre-roll and 16 kHz mono PCM16.
- All pair with Gemma E4B in llama.cpp or Kobold and AudioCpp Supertonic TTS.
- Each runtime uses its compatible Nemotron 3.5 Q8 conversion.
- GGUF files are not interchangeable by assumption.

## No streaming option silently

- No streaming option silently falls back to offline decoding.

| Engine option | Settings | Transport |
| --- | --- | --- |
| `audiocpp-nemotron` | `AUDIOCPP_VAD`, port 8894 | Chunked PCM/SSE. One AudioCpp ASR/TTS server |
| `nemo-speechcpp` | `NEMO_SPEECHCPP_ASR`, port 8899 | Realtime WebSocket. Separate TTS server |
| `parakeetcpp-nemotron-streaming` | `PARAKEETCPP_STREAM_ASR`, port 8900 | CPU C API behind owned chunked PCM/SSE server. Separate TTS |

Start Language-Practice from the workbench Language-Practice tab, select the engine on the
Full stack test tab (`nemo-speechcpp` or `parakeetcpp-nemotron-streaming`), then press **Start listening**.

NeMo uses an owned Node helper with built-in WebSocket support. No npm packages.
The helper starts with microphone setup, before turn timing. Native endpointing
is set to 10 seconds. The shared Silero event sends the actual commit. Model
sessions are independent per turn and capped at two. Stop/idle/shutdown clean up.

## Parakeet CPU library

The release's `parakeet-v*-lib-win-cpu-x64.zip` asset carries the streaming DLL, so
the update installs it into `frameworks/asr/parakeetcpp/cpu-stream/` and official
`cpu/` and `vulkan/` stay intact. One active native stream is allowed. Overlap
returns 429.
The updater lists it as optional/manual, excluded from routine rebuilds.
Vulkan Nemotron streaming remains disabled after the recorded access violation
no newer stable release fixing it was found. Retry after a relevant fix.

Physical microphone/acoustic echo, multilingual accuracy and interruption remain
unverified. Practice pauses recognition during tutor generation/playback.
