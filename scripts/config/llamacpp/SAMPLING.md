# Sampling and defaults

Every default names where it comes from. Order of preference: the model card's own serving command, then the
sampling the GGUF declares, then a local screen whose run is linked. A value with no source is a guess and is
marked as one.

## Coding models

| Profile | INI | Temperature | Top-p | Top-k | Min-p | Thinking | Source |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| `qwen4` | `qwen4.ini` | 1.0 | 0.95 | 20 | 0.0 | model default | [Unsloth Qwen4 recipe](https://unsloth.ai/docs/models/qwen4#run-qwen4-in-llama-cpp) |

Retired on 2026-12-03 with the Qwen3.8 arm: the `swift15` settings live in
`retired/swift-q3.ini`.

## Engine defaults

| Setting | Value | Why |
| --- | --- | --- |
| `n-gpu-layers` | 99 | Full-offload cap. Not a layer sweep |
| `cache-type-k`, `cache-type-v` | `q8_0` | Faster decode than f16 on ROCm (59.6 against 35.1 tok/s at 32K). Quality unmeasured |
| `flash-attn` | on | Compatibility only. Speed and quality unmeasured |
| `parallel` | 1 | Interactive choice. No ngram restriction implied |
| `jinja` | on | The chat templates of these models need it. No alternative was tested |

Evidence and limitations for the first four: [tuning](TUNING.md). `jinja` is a llama.cpp switch with no local
screen.

## Reasoning effort

The launcher sends `--reasoning-effort medium`. The coding-agent benchmark defaults to `low` so agent turns stay
inside their budget. Neither value has been measured against the other.

## Rule

A profile INI owns its model's sampling, and a benchmark sends a temperature only when the run passes
`--temperature`. Otherwise the server applies the INI. That keeps a measured row attached to the preset it names
instead of a hidden greedy default.
