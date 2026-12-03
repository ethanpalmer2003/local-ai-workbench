# Audio models

Model files live under `data/huggingface/models/audiocpp/`; the installed AudioCpp build
registers every family listed in [server.json](server.json). Ids, download sizes and output
modes are owned by the [model catalog](../models/catalog.json), and `server.json` loads the
same entries.

| Family | Use |
| --- | --- |
| `supertonic` | Practice default. 31 languages, preset voices `M1`-`M5`/`F1`-`F5`, no cloning, streaming. One self-contained GGUF. |
| `breeze_tts` | Voice cloning plus instruction-driven design; streaming. |
| `ming3_tts`, `ming3_audio` | Named voices such as `US_James`; the heavier checkpoint is Complete WAV only. |
| `fish_drama3` | Heavy, CPU-expert offload; streaming. Selectable and untested: no arm runs it. |
| `kokoro_tts` | One multilingual package kept selectable and untested; the compact, Q4 and `.pth` conversions are dropped. |

Every selectable TTS row carries `coverage`: `tested` names a model a live arm speaks with
(`LIVE_TESTED_TTS_MODELS` in [launcher_speech.py](../../launchers/launcher_speech.py)), and
`untested` is reachable by hand only.

Supertonic, Ming and Drama play at 44100 Hz. Lemonade cannot load audio.cpp GGUFs: its own catalog
serves `kokoro-v1` plus MOSS TTS entries, so Supertonic stays on AudioCpp and KoboldCpp.

Supertonic voices: `M1`, `M2`, `M3`, `M4`, `M5`, `F1`, `F2`, `F3`, `F4`, `F5`. `F1` is
the practice default; change `SUPERTONIC_TTS.voice` and the `default_request_options`
voice in [server.json](server.json) together, then restart the speech server.

KoboldCpp 1.124.2 serves the same GGUF natively through `--ttsmodel`; it ports a subset of
the audio.cpp families, so files are interchangeable and options are not. Its speech
endpoint reads the top-level `voice` and ignores `options.voice_id`, while AudioCpp accepts
either. The launcher therefore sends `voice` to native KoboldCpp and `options.voice_id`
through the AudioCpp proxy, which strips `voice` for preset-voice models.

## Backends

Vulkan is the default backend, and both release arms are installed from their zips. The 2026-12-03 screen of
0.9.7 put Vulkan at RTF 0.34 against 0.76 on the ROCm release arm (three requests each, same text), so the
ROCm arm runs only when asked with `--backend rocm-release`; it also returned shorter audio for that text,
1.92 s against 2.56 s. Its zip is `audiocpp/rocm`, the `-rocblas-test` asset in
`frameworks/audiocpp/rocm`; installed 2026-12-03 as audio.cpp 0.9.7 at `b913f2e`, which reports
`hip_backend: dynamic` and loads rocBLAS from the local ROCm 10.2 install, so `--version` prints
`backends: cpu,hip` there. The third arm, a local build against the installed ROCm 10.2, is parked as a
later test; `bat/build_frameworks.bat --only audiocpp` compiles it when that test starts.

## Test page

- Start `bat/browser/launch_test.bat`; the TTS model selector lists the configured families.
- Existing character voices use reference cloning.
- Streaming and Complete WAV are both available except where a family rejects streaming.
- Instruction maps to the native field each family takes (`instruction` or `instruct`).
- Models load lazily; selecting a dropdown does not synthesize speech.

## Brief checks

```powershell
python -m scripts.tests.cases.audiocpp.audiocpp_backend_compare --case ming3-tts
python -m scripts.tests.cases.audiocpp.audiocpp_backend_compare --case ming3-audio --loaders-only
python -m scripts.tests.cases.audiocpp.audiocpp_backend_compare --case ming3-audio --backend vulkan
```

- Omit `--backend` to check both official builds sequentially. Default: one short warmup and one
  measured request. `--text`, `--repeats`, `--timeout` are available.
- Generated smoke configs contain only the selected model. Existing services on test ports are
  preserved or refused.
- A single sentence is a compatibility screen, not a quality or ranking benchmark.
- Supertonic synthesized English, French and Japanese on the Vulkan backend in a one-request
  check. Its first timing pair against the parked Kokoro packages is recorded in
  [the TTS screen](../../tests/notes/SUPERTONIC-TTS-SCREEN.md): RTF 0.027 against 0.033, 481 MiB
  against 694 MiB peak process VRAM.

Editable native model and session options: [server.json](server.json). Model guides:
[TTS](https://github.com/0xShug0/audio.cpp/blob/v0.9.4/docs/models/ming3_tts.md),
[heavier](https://github.com/0xShug0/audio.cpp/blob/v0.9.4/docs/models/ming3_audio.md).
Pinned download identities stay in the [model catalog](../models/catalog.json); bulk restore
remains opt-in.
