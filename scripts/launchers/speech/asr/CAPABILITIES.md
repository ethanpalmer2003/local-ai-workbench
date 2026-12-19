# ASR capabilities

[Multi-use arrangements and test counts](MULTIUSE.md) cover shared models,
multiple servers, concurrent ASR/chat/TTS and interruption handling.

[Generated ASR engine inventory](GENERATED-ASR-ENGINES.md#coverage-and-capabilities) is the single
table of startup choices, file profiles, recognition groups, VAD support and coverage status. Change
its owner data in `launcher_profiles.py`, `ASR_FILE_PROFILES` or `coverage.py` and regenerate it.
Profile counts, streaming/VAD terminology and pacing status: [CAPABILITIES-NOTES.md](CAPABILITIES-NOTES.md).
