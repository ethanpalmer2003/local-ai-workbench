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

## Blocked by GPU vendor

These are popular and queue nowhere here because this card is AMD. LocalAI is blocked by its OS, not by
the vendor, so it stays in the list above.

| Engine | Requirement | Why not this host |
| --- | --- | --- |
| Basalt | NVIDIA Blackwell (sm_120), CUDA 13 | RX 7800 XT is RDNA3; an RTX 40 card can only be a secondary expert tier with a special build |
| TensorRT-LLM | NVIDIA GPU and TensorRT | no AMD backend |

## Updating and retesting

`bat/update_frameworks.bat` updates the catalog rows in [UPDATES.md](../../download/frameworks/UPDATES.md);
it does not update everything on this page.

| Engine | Update | Retest |
| --- | --- | --- |
| llama.cpp, KoboldCpp, Loom | `bat/update_frameworks.bat` | [coding engines](README.md), [Loom TODO](../../../notes/TODO.md) |
| Avalon | re-enable its `in_use` row, then update; skipped today | `bat/benchmarks/benchmark_strata_avalon.bat --engines avalon` |
| HRX | [HRX merge/build](../../download/frameworks/UPDATES.md#hrx); disabled in routine updates | the same command's discovery step |
| Strata | update inside the app | `bat/benchmarks/benchmark_strata_avalon.bat --engines strata` |
| Lemonade Server | its own installer; no catalog row | `bat/benchmarks/benchmark_framework_compare.bat` |
| GAIA / gaiacpp | its own installer; not tracked | not measured |

A retest after an update uses the arm that owns the row, so the new build meets the same prompt contract
and weights. Loom and HRX also print their device line first; that line is the result to keep when the
engine still cannot see the card.

Owners: [parking reasons](../../config/shared/deferred.yaml), [trial candidates](TRIAL-ENGINES.md),
[build faults](../../../notes/UPSTREAM-INDEX.md), [llama.cpp builds](../../config/llamacpp/BUILDS.md),
[Avalon screen](../MODEL-COMPARISONS.md), [platform class](../../download/frameworks/PLATFORMS.md), and
[pending work](../../../notes/TODO.md).
