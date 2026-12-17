# Coding engine ranking

Method: the coding-agent benchmark with Pi, the local `whitespace`, `duration` and `ledger` tasks, one repeat, 32K
context unless a pick says otherwise. Sampling comes from the arm's profile. Times include harness startup and tools.
Rows are dated snapshots for their stated build, not claims about later builds. The underlying numbers live in run
artifacts under `data/benchmarks/coding_agent/`.

## What to run

1. Default coding engine: llama.cpp `vulkan`, the rolling build. It wins the 27B median and supports the widest set
   of models.
2. Long context at the 128K tier and beyond: the same build, since ROCm collapses above 64K.
3. Inkling 2 Mini: `vulkan` b12651, which runs the `Mainline_Support` copy on every task. The `unsloth` arm is
   retired, so its decode-rate numbers are history.
4. Flash Next: Strata. Avalon is the fallback if Strata fails.
5. The one engine fallback is `vulkan-stable`, the latest stable release build. `rocm-lemonade` stays selectable for a model that needs ROCm, not as a second fallback. The earlier `vulkan-1.1.0` and `rocm-lemonade` were within a few seconds of the rolling build at 32K.

## Reading a row

One repeat per task means a few seconds of noise, not a ranking gap. Treat a number as reliable for its stated
build and date only, and re-run the pair when the build changes.
