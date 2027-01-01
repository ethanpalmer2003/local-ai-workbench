# Speech workspace

- `/language-practice` shows an inline Language and prompt section, Supported languages for the selected ASR,
  TTS and LLM models, then conversation, microphone and Send/Cancel.
- `/fullstacktest/` is the Full stack test page with conversation, header toggles for TTS and LLM plus an
  Image button cycling Off, User and LLM, and Measurements.
- ASR is input only and has no active toggle.
- Model settings carries advanced TTS, image and video settings.
- Each message has TTS and image action icons.

`/compare-tts/` is the Compare-TTS view with speech comparison tools. Model settings
embeds the page in settings-only mode with stage runtime and model, voice, delivery, image, video and advanced
TTS controls, without conversation or diagnostics. Views share one [HTML](../../workbench/ui/speech/speech.html) document
and chat controller. Hiding controls changes no model lifecycle or measurements.

- Each header stage selects its model and mode where selectable.
- A header Eviction order list moves stages.
- Header controls also select a combination, Load combination and Reset to default.
- Selecting a combination loads nothing.
- Load combination applies its modes and preloads stages labeled preload.

## Earlier stages unload first

- Earlier stages unload first, defaulting to Video, Image, ASR, TTS, LLM.
- Video defaults to Unloaded.
- Evictable stays resident until another load needs VRAM, then unloads.

- Known VRAM requirements come from model files and GGUF metadata, then measured adapter deltas.
- [Workbench README](../../workbench/README.md) covers mode, eviction and retry rules.
- Workbench-served pages hide residency spans and the lifecycle note.
- The Full stack test toggles choose active TTS and LLM.
- The Image button cycles Off, User and LLM for normal requests.

## Image mode and stage

- Image mode and stage availability gate image requests.
- Generate video needs Video not Unloaded.

The workbench Tests rows embed private `/language-practice/`, `/compare-tts/` and `/fullstacktest/`. The workbench serves the pages and dispatches their APIs in-process.

Model selection, residency and saved UI state: [PRACTICE-MODELS.md](PRACTICE-MODELS.md).

## Conversation

- The text box sits left of the conversation. Images in the conversation stay compact.
- Choose language, CEFR level and brief corrections. Type or toggle the microphone
  beside Send/Cancel. Disable auto-send to review recognized text first.
- Cancel aborts browser requests/playback. Clear and Save sit beside Conversation.
  Clear stops capture. Save downloads conversation JSON. Enabled models stay loaded
  until unchecked or unloaded together.
- Languages use the selected ASR, TTS and LLM overlap. Disabled stages fall back to ASR
  coverage or installed voices. Unknown coverage is explicit.
- Native llama-ui can use the same speech gateway through the [speech adapter](../../llamacpp/SPEECH-UI.md).

## Measurements

- Collapsed initially, newest first. Each row captures the actual model identity
  switching models never relabels history. Unknown older identities say Not recorded.
- Server rows separate startup/readiness, explicit AudioCpp loading, requests and
  unload. Inseparable startup/loading is labeled combined. Unknown splits stay null.
  Browser wall times include transfer/cold startup. Live-turn time includes capture/VAD.
- Dated JSONL evidence in `runs/shared-state/logs/asr/shared/practice-lifecycle-*.jsonl`
  includes model, PID, ownership and execution context. These diagnostics do not
  replace [resident benchmarks](../../../benchmarks/README.md).

## Stage load times and residency

Measured 2026-12-17 through [workbench_vram](../../../tests/cases/probes/workbench_vram.py) on the
`llm-image` combination, both stages preloaded. Baseline adapter use was 3.25 GiB of 15.80 GiB.
Evidence: `runs/tests/probes/workbench_vram/unreviewed/2026-12-17/1797560389462566200/artifacts/report.json`.

| Stage | Load time | Resident VRAM | Request process peak |
| --- | ---: | ---: | ---: |
| LLM, configured default | 7.8 s | 7.47 GiB adapter delta | 7.52 GiB |
| Image, Nova3D Q4 sd.cpp | 5.8 s | 2.64 GiB adapter delta | 4.64 GiB |

- Both loaded measured 13.39 GiB adapter total, 10.14 GiB above baseline, 2.40 GiB free.
- Chat then image from the reply peaked at 14.58 GiB adapter total, 1.22 GiB free. The image
  generation transient exceeds its resident load.
- Stage modes decide residency. Nothing preloads image or ComfyUI at workspace start or on selection rebuilds.

Owners: [ASR](shared/practice_asr.py), [LLM](../../llamacpp/chat_models.py),
[TTS](shared/practice_models.py), [selection](shared/practice_selection.py),
[workspace](shared/workspace.py) and [chat adapter](../../llamacpp/language_practice.py). Kobold retains launcher-selected models.
