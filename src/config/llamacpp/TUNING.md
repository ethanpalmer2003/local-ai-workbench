# llama.cpp tuning

## Owners and defaults

- Owners: [profiles](profiles.py), [defaults](defaults.ini), [sampling sources](SAMPLING.md), [build selection](../launcher_base.py).
- `defaults.ini` holds the repeated flags. A model INI keeps its sampling and reasoning, and engine defaults cover the rest. Every sampling value and its source: [sampling](SAMPLING.md).
- Profile values override INI. The launcher supplies the model. Sampling or reasoning may override startup defaults.
- Coding default: `qwen4` on the rolling vulkan build, the llama.cpp default for every use ([builds](BUILDS.md)). `glimmer` also defaults to 128K. The Lemonade server is a different framework.

## Profiles and context

- Profiles: `qwen4` (MoE), `glimmer` (dense, no offload), `glimmer-offload` (one CPU FFN layer). Dense profiles use `--fit off`. `glimmer` refuses launch when free VRAM is short.
- Context tiers come from `src/config/shared/contexts.py`. `REPO_WORK` is the default tier for every coding profile and run. A run changes it with `--context-size`.
- MTP depth and n-gram profile choices are recorded in the profiles. [model memory](../docs/MODEL-MEMORY.md) names the mechanisms.
- Build faults and historical limits: [builds](BUILDS.md), [model benchmarks](../../benchmarks/MODEL-COMPARISONS.md), [pending grids](../../../docs/TODO.md).
