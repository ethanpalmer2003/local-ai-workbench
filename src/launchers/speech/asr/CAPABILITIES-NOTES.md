# ASR capability notes

Terminology that supports the [ASR capabilities](CAPABILITIES.md) and [generated engine inventory](GENERATED-ASR-ENGINES.md).

Each installed engine or model variant is one profile. CPU/GPU variants are profiles, not different
recognition models. This groups the selected models, not every model each framework can run.

Streaming means stateful incremental recognition. Windowed/live utterance decoding is different.
VAD detects speech/silence. Endpointing decides when a turn ends. Neither implies streaming recognition.
Any offline ASR can receive speech segments from a shared external VAD. That integration is not
automatically present.
