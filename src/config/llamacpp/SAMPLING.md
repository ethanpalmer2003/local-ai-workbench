# Sampling and defaults

Every default names where it comes from. Order of preference: the model card's own serving command, then the
sampling the GGUF declares, then a local screen whose run is linked. A value with no source is a guess and is
marked as one.

## Coding models

| Profile | INI | Temperature | Top-p | Top-k | Min-p | Thinking | Source |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| `qwen4` | `qwen4.ini` | 1.0 | 0.95 | 20 | 0.0 | on, low | [Unsloth Qwen4 recipe](https://unsloth.ai/docs/models/qwen4#run-qwen4-in-llama-cpp) |
| `glimmer` | `glimmer.ini` | engine | engine | engine | engine | on, low | No model-card recipe. framework defaults |

## Engine defaults

| Setting | Value | Why |
| --- | --- | --- |
| `n-gpu-layers` | 99 | Full-offload cap. Not a layer sweep |
| `cache-type-k`, `cache-type-v` | `q8_0` | Faster decode than f16 on ROCm (59.6 against 35.1 tok/s at 32K). Quality unmeasured |
| `flash-attn` | on | Compatibility only. Speed and quality unmeasured |
| `parallel` | 1 | Interactive choice. No ngram restriction implied |

Evidence and limitations for these: [tuning](TUNING.md).

## Reasoning effort

Coding profiles default to reasoning on with `--reasoning-effort low`. Chat models default to reasoning off:
language practice and the KoboldCpp external server both send `--reasoning off --reasoning-budget 0
--no-reasoning-preserve`. The zero budget stops templates that default thinking on from spending the reply
allowance on hidden reasoning.

## Rule

A profile INI covers its model's sampling when a sourced recipe exists. otherwise llama.cpp defaults apply. A
benchmark sends a temperature only when the run passes `--temperature`. Otherwise the server applies its preset.
That keeps a measured row attached to the preset it names instead of a hidden greedy default.
