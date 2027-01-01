# AudioCpp and TTS

[Model languages and offline query](../../../../config/notes/GENERATED-LANGUAGE-MATRIX.md).

- [Silero automatic ASR turns](ASR-VAD.md): Nemotron/TTS server plus a tiny CPU VAD helper. Saved-file launcher and streaming integration API. The browser loop and gateway session: [streaming integration](ASR-VAD-STREAMING-INTEGRATION.md).

AudioCpp serves the practice TTS runtime. Prioritize natural multilingual
speech and latency. Listening checks are separate.
The practice model and voice come from `LANGUAGE_PRACTICE.tts_model` and the
[AudioCpp server config](../../../../config/speech/both/audiocpp/server.json). [language notes](../../../../config/notes/GENERATED-LANGUAGE-MATRIX.md)
cover their coverage. Kokoro is parked: its packages stay installed but nothing selects them.

Nemotron and the practice TTS model share one server.

- Full stack test: the workbench Tests row (Full stack test tab). Header toggles control active TTS, LLM and Image for normal requests, while ASR is input only. Advanced TTS, image and video settings live in Model settings. Video starts in its lifecycle default mode. see the [practice workspace](../../../speech/asr/PRACTICE-WORKSPACE.md). The workspace serves the page. Native Vulkan is default `--build` follows launcher config.
- ROCm: updater `--only audiocpp/rocm`. Installs under `frameworks/audiocpp/rocm/`. Compare with Vulkan using `python -m scripts.tests.cases.probes.audiocpp.audiocpp_backend_compare`. [test status](../../../../tests/notes/STATUS-INDEX.md).
- Both release executables live directly in `frameworks/audiocpp/{vulkan,rocm}/`. Updater flattens vendor build folders. Older ROCm variants stay under `additions/rocm/`.
- Brief tests: `python -m scripts.tests.cases.probes.audiocpp.audiocpp_backend_compare --case breeze2` and `--case supertonic` cover the remaining families. [Audio model setup](../../../../config/speech/both/audiocpp/MODELS.md). Default is one warmup and one measured short sentence per official backend.
- Editable native modes/models/session options: `config/audiocpp/server.json`. Python service/playback selection: `AUDIOCPP_SERVICE`. Supertonic presets: `SUPERTONIC_TTS`. Request defaults: `AUDIOCPP_SPEECH`.

## The server links eSpeak

- The server links eSpeak NG and MeCab for its own frontends `AUDIOCPP_SPEECH` covers both paths and `AUDIOCPP_ESPEAK_LIBRARY`/`AUDIOCPP_ESPEAK_DATA`/`AUDIOCPP_MECAB_LIBRARY` carry them. Provision the pinned portable DLL/licenses with `python -m scripts.download.frameworks.speech.both.audiocpp.windows.setup_mecab`. It installs no Python package.
- Standalone reads native JSON. Shared GPU and CPU speech configs derive in `runs/shared-state/generated/audiocpp/`. [Ownership](../../../../config/notes/DERIVED-OUTPUTS.md).

## Full stack test page

- [Speech workspace](../../../workbench/ui/speech/speech.html) and Kobold Lite share [pcm_audio.js](../../../workbench/ui/shared/browser/pcm_audio.js), with independent overrides.
- Page initialization reads `/proxy/config`. Generation remains disabled if this fails. After Python edits, restart the proxy and refresh defaults.
- One [speech workspace](../../../speech/asr/PRACTICE-WORKSPACE.md) covers the page and the optional ASR, LLM and TTS stages. It relays every speech request through the AudioCpp proxy, which no longer serves a page of its own.
- The page starts its practice and test views on the configured practice and test models. A last-used tone shows as a note, never as a filled-in default.
- Ming is selectable as a TTS model. Its playback rate is 44100 Hz and Instruction maps to native `instruct`.

### Clone reference quality

- Clone reference quality: `python -m scripts.review.voice_references` lists the chosen clip per voice and flags sound annotations, scene text, broken characters and missing clips. The audio itself lives in the local overlay.
- HTTP PCM/WAV and SSE feed one decoder/player. SSE expects PCM delta events plus completion. Compressed audio falls back to complete decoding.
- Select launcher default to clear saved transport overrides. Native model mode must support the requested response. Client streaming flags do not change loaded model mode.

## Restart management

- Proxy/backend/both controls respect readiness, active work, cancellation and ownership. [Shared restart code](../../../proxy_restart.py).

Delivery, streaming trade-offs and tone/text processing: [TTS-DELIVERY.md](TTS-DELIVERY.md).

- [shared GPU](../../../../config/notes/SHARED-GPU.md), [images on demand](../../../../config/notes/IMAGE-ON-DEMAND.md).
