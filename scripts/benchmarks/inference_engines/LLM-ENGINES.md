# LLM inference engines

What this host has for local text generation, what runs, and what is broken or blocked. One row per engine
project; a build or flag stays in the owning guide. Installed means a local binary or tree exists here, not
that the engine is selected. Platform class stays in [PLATFORMS.md](../../download/frameworks/PLATFORMS.md);
this page owns status and verdict.

## Working

| Engine | Backend here | Evidence |
| --- | --- | --- |
| llama.cpp | Vulkan (default), ROCm (Lemonade build) | both serve; ROCm needs the Ryzen iGPU hidden and loses prefill above 64K |
| KoboldCpp | CPU (`nocuda`) | serves language practice |
| Lemonade Server | wraps llama.cpp | passed the recorded practice comparison; the row is stale, so re-run it before quoting |
| Strata | ROCm app | serves the 27B arm; slower than llama.cpp on coding |
| Avalon | ROCm/HIP (local build), CUDA upstream | paired screen at 27.6-34.1 tok/s decode, 61-65 prefill; fallback for Flash Next only |

## Broken

Expected to work here; the fault is in a moving engine or its device layer, not in the card or the OS.
Retest after an update and keep the first failing line. Each row names the date and version of its last
failing run, so a retest that passes moves the row instead of leaving a claim that reads as current.
`Expected?` is the triage: `no` is an engine fault on a platform upstream supports, `yes` is a known
platform gap. Blocked is expected by definition, because the vendor or OS excludes it.

| Engine | Broken as of | Expected? | What fails | Next |
| --- | --- | --- | --- | --- |
| Loom | 2026-12-03, 0.3.0 | No: RDNA 3 on Windows is a documented target, and libamdf activates the card | `loom-run --list_devices=amdgpu` lists no device, so `loom-serve` exits with `NOT_FOUND; no AMD endpoint matches` (`driver.c:844`); `amdf-info --device=rdna://1 --activate` returns `Activation: OK` but publishes no queue families, and the cached Qwen2.5 0.5B port fails lowering on Vulkan and task in 0.3 s (`LOWERING/045 ... target_mismatch`) | the AMDF queue discovery is new and still moving; file the zero-queue evidence upstream, and note both local ports lower only for AMDGPU |
| [HRX](../../config/llamacpp/HRX.md) | 2026-12-03, source `bef40395` | Yes: upstream has not validated Windows, and ROCr sees the card here | `hrx-info` reports `amdgpu: 0 devices` with either ROCr DLL and any `ROCR_VISIBLE_DEVICES`, while HIP's `hipInfo` lists the RX 7800 XT; the three registered fixes drift against that head | HRX's Windows runtime path is the gap; build upstream alone first |

## Blocked

Known unsupported on this host. These are not retested; the reason is the hardware or the OS, not a bug.

| Engine | Blocked by | Why |
| --- | --- | --- |
| Basalt | GPU vendor | NVIDIA Blackwell (sm_120), CUDA 13; RX 7800 XT is RDNA3 |
| TensorRT-LLM | GPU vendor | NVIDIA GPU and TensorRT; no AMD backend |
| LocalAI | OS | no Windows release |
| ExLlama family (hipfire, TabbyAPI) | OS | Linux with ROCm and EXL2/EXL3 weights |

## Not installed

Queued or deferred, with no blocker yet:

- RustingStrata and LexiEngine are trial candidates in [TRIAL-ENGINES.md](TRIAL-ENGINES.md).
- Text generation WebUI has a portable Windows zip but no planned install.
- GAIA's gaiacpp is an agent harness, not an engine; its standalone binary is tracked as a release asset, while the desktop app updates itself.

## Updating and retesting

`bat/update_frameworks.bat` updates the catalog rows in [UPDATES.md](../../download/frameworks/UPDATES.md);
it does not update everything on this page.

| Engine | Update | Retest |
| --- | --- | --- |
| llama.cpp, KoboldCpp | `bat/update_frameworks.bat` | `bat/benchmarks/retest_working_llm_engines.bat` |
| Loom | `bat/update_frameworks.bat` | `bat/benchmarks/retest_broken_llm_engines.bat` |
| Avalon | re-enable its `in_use` row, then update; skipped today | working retest |
| HRX | `bat/update_frameworks.bat` (source), then `bat/build_frameworks.bat --build --only hrx` | broken retest after the build |
| Strata | update inside the app | working retest |
| Lemonade Server | its own installer; no catalog row | working retest |
| GAIA / gaiacpp | `bat/update_frameworks.bat` (standalone binary); the desktop app updates itself | not measured |

The [broken retest](../../../bat/benchmarks/retest_broken_llm_engines.bat) is the default: Loom and HRX
only. The [working retest](../../../bat/benchmarks/retest_working_llm_engines.bat) re-runs a short arm for
each working engine. Both record a report under `runs/benchmarks/inference_engines/retest/` and leave the
engine's own evidence to its arm. A retest uses the same prompt contract and weights as the row it checks.
Loom passes when the AMD device opens, the server stays up and the cached model registers; serving a request
is the next check. HRX passes when discovery sees a device.

Owners: [parking reasons](../../config/shared/deferred.yaml), [trial candidates](TRIAL-ENGINES.md),
[build faults](../../../notes/UPSTREAM-INDEX.md), [llama.cpp builds](../../config/llamacpp/BUILDS.md),
[Avalon screen](../MODEL-COMPARISONS.md), [platform class](../../download/frameworks/PLATFORMS.md), and
[pending work](../../../notes/TODO.md).
