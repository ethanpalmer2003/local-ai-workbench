# Engines to trial

The queued engines are the `untested` rows in the [roster](GENERATED-LLM-ENGINES.md), including
RustingStrata, LexiEngine, Carnelian, Crimson and Project Maya. Membership and status are owned by
[inference_engines.yaml](../../config/shared/inference_engines.yaml). None is installed, so each stays out of
every run until one is. Each speaks an OpenAI-compatible API, reached through the `--engine endpoint` arm of
[the coding-engine runner](README.md), and leaves `untested` once it loads a local model.

A trial starts by proving the engine starts at all and serving one installed GGUF, before any comparison
row is recorded.

## What a trial records

1. The version string and the engine's own first line (driver, subgroup, device-coherent memory).
2. Startup, cold prefill, decode and TTFT from the engine's own timings, on the same prompt contract as
   [the cross-engine runner](README.md).
3. The failure reason, kept verbatim, when the engine refuses the card, the context or the model.
