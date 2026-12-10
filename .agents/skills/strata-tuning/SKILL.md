---
name: strata-tuning
description: Use when the user wants Strata faster, asks which Strata settings or profile to use, or wants a decode/prefill comparison on this machine. Covers the Inkling 32K profile, the reference harness and the safe order of knob changes.
---

# Tuning Strata on this box

Hardware ceiling: RX 7800 XT 16 GB, 31 GiB RAM. Any claim needs a measured pair, never a single run.

## One delivered profile

| profile | decode | cold prompt read |
| --- | ---: | ---: |
| [strata.json (`inkling` entry)](../../../scripts/config/strata/strata.json) | ~48 tok/s (short probe) | ~67 tok/s (20-token prompt) |

- The profile loads Inkling 2 Mini IQ3_XXS through the `strata-inkling` shape at 32K. Long-task numbers are not measured yet.
- The earlier Flash Next decode/prefill pair is retired with its pack. Do not reuse those expectations for Inkling.

## Measure

```powershell
# issue #3695 protocol: warm decode runs, cold prompt read, cache reuse
python -m scripts.benchmarks.inference_engines.benchmark_strata_reference --strata-config <a> --strata-config <b>
# agent wall time, matched prompts
python -m scripts.benchmarks.coding_agents.shared.benchmark_agents --backends strata --tasks proverb --repeats 1 --strata-config <a>
```

Both run the shared preflight and free their own ports.

## Knobs, in order of effect

1. `--vram-experts-gb` and `--ram-experts-gb`: the expert offload split, the largest lever.
2. `--max-context`: 32K is the tested default. Raising it spends KV memory and needs a fresh fit check.
3. `--draft off|on`: speculation is off in the delivered profile. Measure before enabling it.
4. `--kv fp16|int8|q4_0`: smaller KV can buy context or expert room, at a quality cost.

Change one knob per run. Matched offload, KV type and context or the comparison means nothing. Details: [llm guide](../../../scripts/benchmarks/inference_engines/README.md), [config guide](../../../scripts/config/strata/README.md).
