# Additional ASR engines

[Generated ASR engine inventory](GENERATED-ASR-ENGINES.md#file-profiles) lists every configured file
profile, its model weights, modes and streaming kind. The catalog covers weight identity. Shared settings
live in [file_profiles.py](../../../config/speech/asr/file_profiles.py). No servers start automatically. The
configured engine is read from `ASR_SERVICE`.

```text
python -m src.launchers.speech.asr.shared.file_cli --list
python -m src.launchers.speech.asr.shared.file_cli --engine nemo-speechcpp --input <path-to-speech.wav> --mode streaming
python -m src.launchers.speech.asr.shared.file_cli --engine speechcpp --input <path-to-speech.wav>
python -m src.launchers.speech.asr.shared.file_cli --engine audiocpp-vulkan --input <path-to-speech.wav> --mode streaming
```

NeMo and AudioCpp require separate GGUF conversions. speech.cpp uses its packed ASR file, not llama.cpp's
main/projector pair. The default backend is Vulkan. llama.cpp stays in front for recognition.

Use mono 16 kHz PCM16 WAV for common file comparisons. `--print-command` previews arguments without loading
weights. `--output transcript.txt` is available for NeMo and AudioCpp. Other CLIs write text to stdout.
Existing output files are refused.

`--mode live` explicitly activates microphone capture for NeMo or speech.cpp. speech.cpp's VAD-driven
utterance recognition differs from Nemotron's stateful streaming. Retired local profiles are recorded in
[RETIRED.md](../../../../docs/RETIRED.md).

Model restore: `download_models.bat --group asr --download`. AudioCpp reads its speech model from
the catalog. Native auto-fetch caches stay inside canonical model roots.
[Downloads and models](#downloads-and-models), [comparison runner](../../../tests/cases/speech/asr/RUNNER.md).

Every configured profile passes brief file checks. Resident adapters are available. Microphone/first-partial
latency and server/browser integration remain unverified. Nemotron streaming explicitly uses CPU because
the installed Vulkan path crashes.

## Downloads and models

Update commands:

```text
<repo>/scripts/windows/update_frameworks.bat --category asr --check-only
<repo>/scripts/windows/update_frameworks.bat --only asr/nemo-speechcpp
```

Remove `--check-only` to update all active ASR entries. Model identities and source revisions live in the
catalog and updater. installed markers stay under `runs/shared-state/`.
