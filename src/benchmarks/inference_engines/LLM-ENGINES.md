# LLM inference engines

[Roster](GENERATED-LLM-ENGINES.md) is the list: every engine, its status here, and the evidence for it.
`inference_engines.yaml` covers those facts. This page covers only what a table cannot say.
Evidence rungs and what each current result supersedes: [the ladder](GENERATED-EVIDENCE-LADDER.md).
A passing higher rung supersedes lower passing rungs of the same engine and model stack.

- `working` serves here. `behind` is measured slower than what is selected. `paused` is work
  stopped by the owner. `blocked` waits on a model, build or platform. `broken` is a fault in a moving
  engine or its device layer. `untested` is a route or trial this host has not installed or run.

Active means installed: the engine folder exists. Inactive rows split into not tried (`untested`) and tried
but not kept (`behind`, `broken`, or uninstalled).
- `builds` lists the supported build targets: `vulkan`, `rocm`, `cuda` and `hrx`. Optional
  `variants` entries override the row status for a narrower `os`, `build` or `gpu` scope. The most
  specific match wins, and unlisted scopes inherit the row.
- `focus` is `generic`, `amd` or `nvidia`. `specificity` orders support breadth as `generic`,
  `vendor`, `architecture` or `card`. `targets` names the README architecture, family or card
  names. `moe_optimized` marks explicit MoE or expert optimization. The roster sorts by specificity,
  then focus, then status.
- A broken status names the date and version of its last failing run.
- A passing retest then moves the row instead of leaving a claim that reads as current.

## Retesting

- The [broken retest](../../../scripts/windows/benchmarks/retest_broken_llm_engines.bat) is the default:
  engine rows marked `broken` in the roster.
- The [working retest](../../../scripts/windows/benchmarks/retest_working_llm_engines.bat) re-runs a short
  arm for each working engine.
- Both record a report under `data/benchmarks/inference_engines/retest/` and leave the engine's own
  evidence to its arm.
- A retest uses the same prompt contract and weights as the row it checks.
- Loom passes when the AMD device opens, the server stays up and the cached model registers.

### Serving a request is

- Serving a request is the next check.
- HRX passes when discovery sees a device.

- The blocked set is not retested, because nothing installs.
- Each blocked row carries `as_of`, the date its OS or vendor claim was read, and the roster prints
  that date.
- A recheck is a read of the upstream install page: an artifact or a GPU-tested CI result newer than
  `as_of` moves the row.
- An untested row moves when its first GPU run is recorded, and that run is the one its `revisit`
  names.
- A behind, paused or blocked engine is not retested until its `revisit` holds.

Updating each engine is in [UPDATES.md](../../download/frameworks/UPDATES.md) for catalog rows and in the
[row itself](../../config/shared/inference_engines.yaml) for the rest. Strata updates inside its app.

## Owners

Status and membership: [inference_engines.yaml](../../config/shared/inference_engines.yaml), rendered by
`python -m src.tools.reporting.engine_roster`. Engine repo popularity:
`python -m src.download.popularity --refresh`. Platform class: [PLATFORMS.md](../../download/frameworks/PLATFORMS.md).
Build faults: [UPSTREAM-INDEX.md](../../../docs/UPSTREAM-INDEX.md). llama.cpp builds:
[BUILDS.md](../../config/llamacpp/BUILDS.md). Cross-engine comparisons: [MODEL-COMPARISONS.md](../MODEL-COMPARISONS.md).
Pending work: [TODO.md](../../../docs/TODO.md).
