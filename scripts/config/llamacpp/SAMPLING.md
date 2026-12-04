# Sampling and defaults

Every default names where it comes from. Order of preference: the model card's own serving command, then the
sampling the GGUF declares, then a local screen whose run is linked. A value with no source is a guess and is
marked as one.

## Coding models

| Profile | INI | Temperature | Top-p | Top-k | Min-p | Thinking | Source |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| `swift15` | `swift-q3.ini` | 1.0 | 0.95 | 20 | 0.0 | on, format auto | [Swift-1.5 27B card](https://huggingface.co/ukisai/Swift-1.5-Qwen3.8-27B-GSQ-RCO-GGUF) |
| `inkling` | `inkling-q3.ini` | 1.0 | 1.0 | 0 | 0.0 | model default | [Unsloth GGUF metadata](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF) |
| `inkling-swift-ista-iq3s`, `inkling-swift-iq3xxs` | `swift-inkling.ini` | 1.0 | 0.95 | 20 | 0.0 | on, `reasoning_effort=max` | [Swift Mini card](https://huggingface.co/ukisai/Swift-Inkling-2-Mini-GGUF), [ISTA-splice card](https://huggingface.co/ukisai/Swift-Inkling-2-GSQ-RCO-GGUF) |

The Swift-1.5 card prints `--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.0` in its llama-server command. The Swift
Inkling cards state "temperature 1.0, top_p 0.95, top_k 20, min_p 0.0, no repeat penalty" and thinking at maximum
effort. The Unsloth Inkling GGUF declares its own temperature 1.0, top-p 1.0, top-k 0 and min-p 0.0, and
[Thinking Machines' card](https://huggingface.co/thinkingmachines/Inkling-2-Mini) gives no sampling of its own, so
the GGUF metadata is the source.

## Engine defaults

| Setting | Value | Why |
| --- | --- | --- |
| `n-gpu-layers` | 99 | Full-offload cap; not a layer sweep |
| `cache-type-k`, `cache-type-v` | `q8_0` | Faster decode than f16 on ROCm (59.6 against 35.1 tok/s at 32K); quality unmeasured |
| `flash-attn` | on | Compatibility only; speed and quality unmeasured |
| `parallel` | 1 | Interactive choice; no ngram restriction implied |
| `jinja` | on | The chat templates of these models need it; no alternative was tested |

Evidence and limitations for the first four: [tuning](TUNING.md). `jinja` is a llama.cpp switch with no local
screen.

## Reasoning effort

The launcher sends `--reasoning-effort medium`; the coding-agent benchmark defaults to `low` so agent turns stay
inside their budget. Neither value has been measured against the other; the 27B profile `swift15-mtp-medium` names
the medium arm when a screen needs it.

## Rule

A profile INI owns its model's sampling, and a benchmark sends a temperature only when the run passes
`--temperature`; otherwise the server applies the INI. That keeps a measured row attached to the preset it names
instead of a hidden greedy default.
