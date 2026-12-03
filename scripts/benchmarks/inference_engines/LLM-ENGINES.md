# LLM inference engines

What this host has for local text generation, what runs, and what stays parked. One row per engine project;
a build or flag stays in the owning guide. Installed means a local binary or tree exists here, not that the
engine is selected. Platform class stays in [PLATFORMS.md](../../download/frameworks/PLATFORMS.md); this
page owns status and verdict.

| Engine | Backend here | Installed | Result on this host | Verdict |
| --- | --- | --- | --- | --- |
| llama.cpp | Vulkan (default), ROCm (Lemonade build) | yes | both serve; ROCm needs the Ryzen iGPU hidden and loses prefill above 64K | Keep; Vulkan is the default, ROCm the fit-context arm |
| KoboldCpp | CPU (`nocuda`) | yes | serves language practice | Keep for practice only |
| Lemonade Server | wraps llama.cpp | yes | passed the recorded practice comparison, whose row is stale | Keep; only the framework comparison runs it |
| Strata | ROCm app | yes | serves the 27B arm; slower than llama.cpp on coding | Keep as its own app |
| Avalon | ROCm/HIP (local build), CUDA upstream | yes | paired screen at 27.6-34.1 tok/s decode, 61-65 prefill | Fallback for Flash Next only |
| Loom | AMD through IREE | yes | `loom-serve` finds no AMD endpoint; the CPU path is unfinished | Blocked; upstream question pending |
| HRX | llama.cpp fork | yes | `hrx-info` reports `amdgpu: 0 devices` | Paused by the user |

Not installed: LocalAI (no Windows release), Text generation WebUI (portable zip, unplanned), the ExLlama
family (Linux/ROCm and EXL2), RustingStrata and LexiEngine (queued trials). GAIA's gaiacpp is an agent
harness, not an engine; it calls Lemonade Server for the model.

Owners: [parking reasons](../../config/shared/deferred.yaml), [trial candidates](TRIAL-ENGINES.md),
[build faults](../../../notes/UPSTREAM-INDEX.md), [llama.cpp builds](../../config/llamacpp/BUILDS.md),
[Avalon screen](../MODEL-COMPARISONS.md), [platform class](../../download/frameworks/PLATFORMS.md), and
[pending work](../../../notes/TODO.md).
