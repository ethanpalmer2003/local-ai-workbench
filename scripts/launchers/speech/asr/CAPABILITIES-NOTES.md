# ASR capability notes

Counts, terminology and status that support the [ASR capabilities](CAPABILITIES.md) and [generated engine inventory](GENERATED-ASR-ENGINES.md).

Each installed engine or model variant is one profile. CPU/GPU variants are profiles, not different
recognition models. This groups the selected models, not every model each framework can run. The
[coverage ledger](../../../benchmarks/speech/asr/coverage.py) enumerates them and covers test readiness,
while run artifacts own the measurements.

Streaming means stateful incremental recognition. Windowed/live utterance decoding
is different. VAD detects speech/silence. Endpointing decides when a turn ends.
Neither implies streaming recognition. Any offline ASR can receive speech segments
from a shared external VAD. That integration is not automatically present.

Paced English checks cover AudioCpp/NeMo/Qwen Parakeet CPU Nemotron now has a paced practice adapter. Physical
microphone latency remains unverified. Upstream features may exceed installed releases. Optional features
require version/asset checks before use.
