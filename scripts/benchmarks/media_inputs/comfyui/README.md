# Saved video benchmarks

- LTX 2.5 I2V runner: `scripts.benchmarks.media_inputs.comfyui.comfyui_video`. Settings screen: `comfyui_settings`. Saved workflows/assets stay beside this component.
- MiniMax H3 runner: `scripts.benchmarks.media_inputs.comfyui.minimax_h3_video` runs the Pika turbo 4-step (`euler`/`simple`, shifts 6/3) and Flex 6-step (`lcm`/`ManualSigmas`, shifts 12/3) adapters on the same input and records startup, node, sampler, decode and VRAM evidence. `--case turbo|flex|all`, `--repeat`.
- Both runners accept `--terminal` or `AI_VISIBLE_TERMINAL=1` to relaunch in a visible console window with the progress bar while the parent waits.
- Current/native workflow ownership: [ComfyUI configuration](../../../config/comfyui/README.md). Native server work is opt-in. Reuse/refuse sessions according to the [test rules](../../../tests/README.md).
- Inputs, seeds, frame counts, typed model paths and prompt-cache behavior must match. Record loading/startup separately from generation/decoding.
- Shared timing records startup and workflow totals. Model loading may occur inside nodes/offloading. Its separate duration stays unknown. First workflow is marked loading-plus-workflow. These totals never qualify as resident inference rankings.

## Workflow comparison and simplification

- The fixed480 pair and the upstream-original template were retired. The default workflow is the only saved LTX I2V workflow. Untiled decode remains available through `--vae untiled` on the default graph.
- Historical completed smoke corrected FPS output to FLOAT. Partial/interrupted comparisons remain incomplete.

## Original-VAE tile sweep

- `--study tiles`, `--study tiles-spatial`, `--study tiles-temporal`: spatial/temporal tile matrices with matched clips and total-time reporting. `--study` also selects the wrapper default, validation arms, and isolated launch cases.
- Smaller tiles may reduce memory while increasing time. Keep original/reference VAE distinct from changed model/workflow conditions.

## Focused settings screens

- Screen at square-equivalent 480. Validate promising candidates at 640 before changing general defaults. Ten-second 480 is optional/lower priority.
- The 640 screen (5 s, 10 s, pinned memory) changed no default.
- Prior scaling found 1024/256 tiling increased total time at 640 by 84.6%. A small-resolution gain did not scale.
- Prompt-cache warmness and GPU-monitor overhead are separate factors. Benchmark one change at a time. Listening/appearance review is additional work.

## Sampled VRAM

- Sampled peaks are lower bounds with missing counters left null. The shared monitor and its limits are owned by [execution and reporting](../../../tests/EXECUTION-AND-REPORTING.md).
- Preserve execution token, counters unavailable/null values, CPU/RAM and stage labels.
- Historical `runs/tests/probes/comfyui_video/` was retired to trash. New results follow `data/benchmarks/comfyui/`.
- [Estimates](../../../tests/notes/ESTIMATES.md), [TODO](../../../../notes/TODO.md). Additional quality/autotune/scaling checks remain deferred.
