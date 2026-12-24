# Saved video benchmarks

- LTX 2.5 I2V runner: `scripts.benchmarks.media_inputs.comfyui.comfyui_video`. Settings screen: `comfyui_settings`. Saved workflows/assets stay beside this component. `--model-file`, `--encoder-file` and `--prompt` override the saved workflow for isolated comparisons.
- MiniMax H3 runner: `scripts.benchmarks.media_inputs.comfyui.minimax_h3_video` runs the Pika turbo
  4-step (`euler`/`simple`, shifts 6/3) and Flex 6-step (`lcm`/`ManualSigmas`, shifts 12/3) adapters
  on the Q4_K base. It records startup, node, sampler, decode and VRAM evidence. `--case
  turbo|flex|all` (default turbo), `--repeat`.
- Both runners accept `--terminal` or `AI_VISIBLE_TERMINAL=1` to relaunch in a visible console window with the progress bar while the parent waits. The model downloaders use the same option.
- Current/native workflow ownership: [ComfyUI configuration](../../../config/comfyui/README.md). Native server work is opt-in. Reuse/refuse sessions according to the [test rules](../../../tests/README.md).
- Inputs, seeds, frame counts, typed model paths and prompt-cache behavior must match. Record loading/startup separately from generation/decoding.

## Shared timing records startup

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

## Higher-quant tests

Single cold runs on 2026-12-20 tested one file at a time with fresh prompt caches. LTX used prompt
`a girl turns around` and `COMFYUI_VRAM_HEADROOM=0`. MiniMax used `turns around and walks away` and
`--vram-headroom 1`.

| Variant | DiT | Encoder | Total s | Sampler s | Decode s | Process peak GiB | Total peak GiB | Min free MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| LTX baseline | UD-Q3_K_XL | Q4_K_M | 134.2 | 91.0 | 18.0 | 12.88 | 15.36 | 447.8 |
| LTX Q4 DiT | UD-Q4_K_XL | Q4_K_M | 130.5 | 87.1 | 16.4 | 13.71 | 15.60 | 204.6 |
| LTX Q5 encoder | UD-Q3_K_XL | Q5_K_M | 123.5 | 80.8 | 16.4 | 13.56 | 15.51 | 292.8 |
| MiniMax baseline | UD-Q3_K_XL | Q4_K_M | 192.1 | 152.8 | 22.2 | 13.27 | 15.22 | 591.6 |
| MiniMax Q4 DiT | Q4_K | Q4_K_M | 191.3 | 153.0 | 22.0 | 13.35 | 15.42 | 390.9 |
| MiniMax Q4 Flex | Q4_K | Q4_K_M | 261.2 | 223.6 | 21.6 | 13.40 | 15.61 | 189.0 |

- Runs: LTX `1797825666974826500` (Q4 DiT) and `1797825817277179000` (Q5 encoder) under `data/benchmarks/media_inputs/comfyui/comfyui_video/windows-16gb/unreviewed/2026-12-20/`. MiniMax `1797823430210917400` (baseline), `1797825958277506900` (Q4 turbo) and `1797827357105687900` (Q4 Flex) under `data/benchmarks/media_inputs/comfyui/minimax_h3_video/windows-16gb/unreviewed/2026-12-20/`.
- LTX baseline is run `1797820588180380300`. Both LTX variants were compared against its cold repeat.
- No clear speed loss for the larger turbo or LTX quants. The LTX Q5 encoder was tried and raised
  sampled VRAM. Sampler work is unchanged by the encoder, so its single-run sampler difference is
  noise.
- When times match, bias toward the larger quant for quality: Q4_K_XL DiT and Q5_K_M encoder for
  LTX, Q4_K DiT for MiniMax. Watch free memory: the LTX runs used no headroom and fell to
  205-293 MiB free.
- MiniMax Flex 6-step is slower than turbo 4-step on the same Q4 DiT and encoder.
  Flex: 261.2 s total and 223.6 s sampler against turbo at 191.3 s and 153.0 s, with 189.0 MiB free.

## Sampled VRAM

- Sampled peaks are lower bounds with missing counters left null. The shared monitor and its limits are owned by [execution and reporting](../../../tests/EXECUTION-AND-REPORTING.md).
- Preserve execution token, counters unavailable/null values, CPU/RAM and stage labels.
- Historical `runs/tests/probes/comfyui_video/` was retired to trash. New results follow `data/benchmarks/comfyui/`.
- [Estimates](../../../tests/notes/ESTIMATES.md), [TODO](../../../../notes/TODO.md). Additional quality/autotune/scaling checks remain deferred.
