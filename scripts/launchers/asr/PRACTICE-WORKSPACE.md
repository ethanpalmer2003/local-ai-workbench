# Speech workspace

`/practice` shows an inline Language and prompt section, Supported languages for the selected ASR, TTS and LLM
models, then conversation, microphone and Send/Cancel. `/test/` is the Full stack test page with conversation,
header toggles for TTS and LLM plus an Image button cycling Off, User and LLM, and Measurements. ASR is input
only and has no active toggle. Image settings and Video live in Model settings. Each message has TTS and image
action icons.

`/test/?embed=comparison` is the Compare voices and models view with only the comparison tool. Model settings
embeds the page in settings-only mode with stage runtime and model, voice, delivery, image, video and advanced
TTS controls, without conversation or diagnostics. Views share one [HTML](../../tests/ui/speech.html) document
and chat controller. Hiding controls changes no model lifecycle or measurements.

Each header stage selects its model and mode where selectable. A header Eviction order list moves stages.
Header controls also select a combination, Load combination and Reset to default. Selecting a combination
loads nothing. Load combination applies its modes and preloads stages labeled preload. Earlier stages unload
first, defaulting to Video, Image, ASR, TTS, LLM. Video defaults to Unloaded. Evictable stays resident until
another load needs VRAM, then unloads.

Known VRAM requirements come from model files and GGUF metadata, then measured adapter deltas.
[Workbench README](../workbench/README.md) owns mode, eviction and retry rules. Workbench-served pages hide
residency spans and the lifecycle note. The full stack test toggles choose active TTS and LLM. The Image
button cycles Off, User and LLM for normal requests. Image mode and stage availability gate image requests.
Generate video needs Video not Unloaded.

The workbench Tests row opens `/test/` through this workspace's AudioCpp proxy.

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
- Native llama-ui can use the same speech gateway through the [speech adapter](../llamacpp/SPEECH-UI.md).

## Measurements

- Collapsed initially, newest first. Each row captures the actual model identity
  switching models never relabels history. Unknown older identities say Not recorded.
- Server rows separate startup/readiness, explicit AudioCpp loading, requests and
  unload. Inseparable startup/loading is labeled combined. Unknown splits stay null.
  Browser wall times include transfer/cold startup. Live-turn time includes capture/VAD.
- Dated JSONL evidence in `runs/state/logs/asr/shared/practice-lifecycle-*.jsonl`
  includes model, PID, ownership and execution context. These diagnostics do not
  replace [resident benchmarks](../../benchmarks/README.md).

## Stage load times and residency

Measured 2026-12-13 against the running workbench: load/unload each hosted stage through
`POST /api/speech-stage`, adapter VRAM from `get_gpu_memory_snapshot` after each step, events in
`runs/state/logs/asr/shared/practice-lifecycle-1797219547989308600.jsonl`. Baseline adapter use was
about 1.95 GiB of 16.1 GiB with every stage unloaded.

| Stage | Load (process + model) | VRAM delta when resident | Unload |
| --- | --- | --- | --- |
| TTS (Supertonic, AudioCpp proxy) | 3.2 s cold and 3.2 s after unload | about 0 GiB (inside baseline noise) | 0.1 s |
| LLM (Gemma 4 E4B IQ4_XS, practice backend) | 5.4 s | +3.1 GiB | 0.4 s |
| Image (Nova3D Q4, sd.cpp) | 3.2 s | +0.7 GiB | 0.1 s |

- Load-on-first TTS pays the 3.2 s load on first press, then generation time only. Always-loaded TTS
  pays 0 s and no measurable VRAM.
- Load-on-first image pays the 3.2 s load on first request. Always-loaded image pays 0 s and about
  0.7 GiB. Per request reloads every request. Stage modes and manual load/unload
  decide residency. Nothing preloads image or ComfyUI at workspace start or on selection rebuilds.
- LLM plus image resident together measured 5.7 GiB adapter total, baseline included. That leaves
  about 10 GiB spare on the 16 GiB card, so an always-loaded LLM-plus-image pairing fits comfortably.

Owners: [ASR](shared/practice_asr.py), [LLM](../llamacpp/chat_models.py),
[TTS](shared/practice_models.py), [selection](shared/practice_selection.py),
[workspace](shared/workspace.py) and [chat adapter](../llamacpp/language_practice.py). Kobold retains launcher-selected models.
