# Coding engine ranking

- Scope: coding-agent benchmark with Pi, the local `whitespace`, `duration` and `ledger` tasks. one repeat. 32K context unless a pick says otherwise. dated snapshots for their stated build.
- Owner: [benchmarks guide](README.md)
- Artifacts: run artifacts under `data/benchmarks/coding_agent/`.

## Method

Sampling comes from the arm's profile. Times include harness startup and tools. Rows are dated
snapshots for their stated build, not claims about later builds.

## Results

- Default coding engine: llama.cpp `vulkan`, the rolling build. It wins the 27B median and supports the widest set of models.
- Long context at the 128K tier and beyond: the same build, since ROCm collapses above 64K.
- Fallback: `vulkan-stable`, the latest stable release build. `rocm-lemonade` stays selectable for a model that needs ROCm, not as a second fallback. The earlier `vulkan-1.1.0` and `rocm-lemonade` were within a few seconds of the rolling build at 32K.

## Decision

Use `vulkan` as the default coding engine, `vulkan-stable` as the fallback, and `rocm-lemonade` only for a model that needs ROCm.

## Limits

One repeat per task means a few seconds of noise, not a ranking gap. Treat a number as reliable for
its stated build and date only, and re-run the pair when the build changes.

## Related

[Model/profile comparisons](MODEL-COMPARISONS.md), [benchmark guide](README.md).
