# Speech workspace models

Model selection, residency and saved UI state for the [speech workspace](PRACTICE-WORKSPACE.md).

## Models

- ASR model is primary. Runtime conversions share one choice. Auto prefers
  AudioCpp, NeMo-Speech.cpp, then parakeet.cpp CPU streaming for Nemotron,
  skipping unavailable runtimes. Other models use available implementations.
  Manual runtime overrides persist per model. The runtime tooltip identifies
  the registered weights. Conversions remain separate files.
- LLM and TTS choices retain their registered model identities.
- Breeze TTS 2 has two selectable rows over the same weights: `Breeze TTS 2: voices` clones a reference voice, and `Breeze TTS 2: voice design` follows the instruction.
- Opening the page starts only the gateway. Each stage header select is Loaded, On demand,
  Per request, Evictable, or Unloaded, with Video defaulting to Unloaded.
  Loaded preloads and stays resident. On demand loads on first request and stays
  resident until unloaded or set to Unloaded. Per request loads for one request and
  unloads after it finishes. Evictable loads on first request and stays resident until
  another load needs VRAM, then unloads itself. Unloaded refuses requests. Requests start
  required services typed messages skip ASR. Load all enabled preloads enabled stages.
  Send and Listen apply pending choices for enabled stages first. The full stack test's
  per-message Generate TTS and Generate image icons send that message's text to TTS and
  image generation. Changes stop capture and unload the previous owned setup.
  Conversation history stays.
- Workbench defaults are plain picks: `DEFAULT_ASR`, `DEFAULT_TTS` and `DEFAULT_LLM`.
  A `language_` combination switches picks to multilingual defaults without loading
  stages. Load combination applies the combination's stage modes and loads its
  resident stages. Reset to default restores the plain picks.
- ASR/TTS/LLM selections persist in `runs/state/asr/shared/practice_models.json`.
  Unloaded stages retain their selection. Explicit CLI ASR selection wins.
- Unchecking unloads that stage's owned model. Unload all releases every owned
  stage and clears the stage toggles.
  AudioCpp ASR/TTS share one lazy server with per-model residency. Its last unload
  stops the process. Shared Gemma audio/chat uses one process only when both select
  the same Gemma weights. A different LLM gets a separate chat server.
  External/unowned services are preserved and reported.
- Startup failures remain visible for retry or another selection. Large/untested
  profiles are not automatically benchmarked. Drama validation remains opt-in.

## Saved state

- Both routes restore `speech-workspace.preferences.v1` (models, language, level, corrections, auto-send) and the `speech-workspace.catalog.v1` cache. Cached controls stay disabled until re-verified, and restoring never loads a model. Pending choices apply on Send, Listen or Load all enabled. Unavailable choices fall back to the server.
- `/test/` Settings (overrides, transport, mode, buffer, rate, voice) never persist: each load refetches `/proxy/config` and resets them. Comparison selections are unsaved. Kobold Lite keeps its own `kobold-audio-streaming`.
