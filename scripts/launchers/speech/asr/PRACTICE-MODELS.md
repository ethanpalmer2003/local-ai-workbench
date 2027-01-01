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
- Opening the page starts only the gateway:
  - Each stage header select is Preload, Load on first, Per request, Evictable, or Unloaded, with
    Video defaulting to Unloaded.

### Preload loads now and

  - Preload loads now and stays resident.
  - Load on first loads on first request and stays resident until unloaded or set to Unloaded.
  - Per request loads for one request and unloads after it finishes.
  - Evictable loads on first request and stays resident until another load needs VRAM, then unloads
    itself.
  - Unloaded refuses requests and typed messages skip ASR.

### Load all enabled stages

- Load all enabled stages preloads them, and Send and Listen apply pending choices for enabled stages first. The full stack test header toggles TTS and LLM for normal requests and has one Image button cycling Off, User and LLM (default LLM). Each message keeps Generate TTS and Generate image icons available independently of the active toggles.
- Normal User image generation uses the user message text. LLM image generation uses the full LLM
  reply and is skipped while LLM is off. Either source adds the selected speaker's visual description
  first and passes installed LoRA files with weights, whose tags the proxy prepends to the prompt.
- The speaker selector links each clone voice to its private overlay description and LoRAs. The
  default speaker selects the default voice and its optional description and LoRAs. There is no
  separate default voice option. Message image actions use that message's text with the same speaker
  visuals.
- The full stack test labels the assistant with the selected speaker name, or Speaker when none is available. Changes stop capture and unload the previous owned setup. Conversation history stays.
- Workbench defaults are plain picks: `DEFAULT_ASR`, `DEFAULT_TTS` and `DEFAULT_LLM`. The
  standalone `/language-practice` page defaults to the multilingual picks (`DEFAULT_ASR`,
  `DEFAULT_MULTILINGUAL_TTS`, `DEFAULT_MULTILINGUAL_LLM`) independently. Workbench pages follow the
  active header selection and leave the combination on `Default` unless the user picks one. A
  `language-` combination switches picks to multilingual defaults without loading stages.

### Combination names list Load

- Combination names list Load on first stages unmarked and Evictable stages after the `evictable`
  label. A `preload` label marks stages that Load combination preloads, and none currently use it.
  Load combination applies the combination's stage modes and preloads its labeled stages. Reset to
  default restores the plain picks.
- ASR/TTS/LLM selections persist in `runs/framework-state/speech/asr/shared/practice_models.json`.
  Unloaded stages retain their selection. Explicit CLI ASR selection wins.
- Active header toggles only choose what normal requests run. Unload all releases every owned stage
  and clears the stage toggles.
- AudioCpp ASR/TTS share one lazy server with per-model residency. Its last unload stops the
  process.
- Shared Gemma audio/chat uses one process only when both select the same Gemma weights. A different
  LLM gets a separate chat server.

### External/unowned services are preserved

- External/unowned services are preserved and reported.
- Startup failures remain visible for retry or another selection. Large/untested
  profiles are not automatically benchmarked. Drama validation remains opt-in.

## Saved state

- Both routes restore `speech-workspace.preferences.v1` (language, level, corrections, auto-send) and per-view model choices (`practice` for standalone `/language-practice`, `workbench` for workbench pages). Cached controls stay disabled until re-verified, and restoring never loads a model. Pending choices apply on Send, Listen or Load all enabled. Unavailable choices fall back to the server.
- `/modelsettings/` overrides (transport, mode, buffer, rate, voice) never persist: each load refetches `/proxy/config` and resets them. Comparison selections are unsaved. Kobold Lite keeps its own `kobold-audio-streaming`.
