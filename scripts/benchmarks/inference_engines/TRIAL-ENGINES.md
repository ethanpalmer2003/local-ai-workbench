# Engines to trial

The queued engines are the `trial` rows of the [roster](GENERATED-LLM-ENGINES.md), with membership and
status owned by [inference_engines.yaml](../../config/shared/inference_engines.yaml). Neither is
installed, so both stay out of every run until one is. Both speak an OpenAI-compatible API, so the
`--engine endpoint` arm of [the coding-engine runner](README.md) is what reaches them. Their rows belong
beside the Avalon arm once one loads a local model here.

Neither supports this host's Windows-native path today, so a trial starts by proving the engine starts at
all and serving one installed GGUF, before any comparison row is recorded.

## What a trial records

1. The version string and the engine's own first line (driver, subgroup, device-coherent memory).
2. Startup, cold prefill, decode and TTFT from the engine's own timings, on the same prompt contract as
   [the paired screen](README.md).
3. The failure reason, kept verbatim, when the engine refuses the card, the context or the model.
