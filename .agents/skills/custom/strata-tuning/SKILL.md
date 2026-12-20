---
name: strata-tuning
description: Use when tuning Strata speed, choosing a profile, or comparing decode and prefill.
---

# Tuning Strata on this box

Hardware ceiling: RX 7800 XT 16 GB, 31 GiB RAM. Any claim needs a measured pair, never a single run.

## One delivered profile

| profile | decode | cold prompt read |
| --- | ---: | ---: |
| [strata.json (`qwen4` entry)](../../../../scripts/config/strata/strata.json) | ~70 tok/s at 32K | measured per run |

- The profile loads Qwen4-35B-A3B UD-IQ4_XS through the `strata-q4-lite` shape.

## Measure

```text
# issue #3695 protocol: warm decode runs, cold prompt read, cache reuse
python -m scripts.benchmarks.inference_engines.benchmark_strata_reference --strata-config <a> --strata-config <b>
# agent wall time, matched prompts
python -m scripts.benchmarks.coding_agent.shared.benchmark_agents --backends strata --tasks proverb --repeats 1 --strata-config <a>
```

Both run the shared preflight and free their own ports.

## Knobs, in order of effect

1. `--vram-experts-gb` and `--ram-experts-gb`: the expert offload split, the largest lever.
2. `--max-context`: 32K is the tested default. Raising it spends KV memory and needs a fresh fit check.
3. `--draft off|on`: speculation is off in the delivered profile. Measure before enabling it.
4. `--kv fp16|int8|q4_0`: smaller KV can buy context or expert room, at a quality cost.

Change one knob per run. Matched offload, KV type and context or the comparison means nothing. Details:
[llm guide](../../../../scripts/benchmarks/inference_engines/README.md) ,
[config guide](../../../../scripts/config/strata/README.md) .
