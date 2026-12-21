# ComfyUI tuning

RX 7800 XT ROCm measurements. Runner: [video benchmark](../../benchmarks/media_inputs/comfyui/README.md).

## Default launch case

`bat/windows/browser/comfyui/launch_comfyui.bat` starts the `smart-memory-off-0111` case: Sage attention,
cache off, flash-attention Triton autotune on, Triton backend off, dynamic VRAM on, smart memory off, and
`--vram-headroom 1`.

- Change one flag at a time through `--study` (`smart-on`, `autotune-off`, `triton-on`,
  `dynamic-off`). Keep the default until a comparison shows a gain.
- Smart memory stays off. Autotune and dynamic-VRAM flags have isolated runs only, not a settled default.
- `VRAM_HEADROOM=1` adds `--vram-headroom 1` (override with `COMFYUI_VRAM_HEADROOM=<GB>`). Without
  headroom the card reached 15.53 GiB total with 273 MiB free (`1797820976736760300`) and Windows
  paging can freeze the desktop. `--reserve-vram` is the older, looser control (issue #15666).
- No flag caps GPU compute %. `--cpu-vae` moves VAE decode to CPU. Priority classes need HAGS on.
  Process Lasso can set ComfyUI GPU priority to Idle. Below Normal changes nothing in published tests.

## What the screens measured

- Triton backend on against baseline, matched 480p 5 s clips (1 cold + 2 warm per arm,
  regenerated 2026-12-13):
  - Warm medians: 57.6 s total / 46.0 s sampler with Triton on, against 57.7 s / 46.1 s baseline.
  - No gain at 480, so Triton stays off. VRAM peaks match at 15.1-15.2 GiB.
  - Cold totals differ by prompt-cache warmth (63.6 s baseline ran first), not the flag.
  - Runs `1797189349518233900` and `1797189566854373400` under
    `data/benchmarks/media_inputs/comfyui/comfyui_video/windows-16gb/unreviewed/2026-12-13/`.
- Screen at square-equivalent 480, then confirm at 640: a low-resolution gain has not survived the 640 check. [Benchmark note](../../benchmarks/media_inputs/comfyui/README.md) covers the number. [TODO](../../../notes/TODO.md) covers the gap.
- Record decode and total time separately. Sampled VRAM is a lower bound.

## MiniMax H3 and LTX 2.5 comparison

Matched workload on 2026-12-20: overlay image `1.jpg`, prompt `a girl turns around`, 416x544, seed 42, 24 fps,
10 s target, smart-memory-off launch.
LTX outputs 241 frames. MiniMax outputs 243 frames. Single cold runs include model loading. LTX repeat 2 is warm.
VRAM is the sampled process peak and sampled adapter total. Minimum free is the lowest sampled adapter free memory.

| Run | Steps | Total s | Sampler s | Decode s | Process peak GiB | Total peak GiB | Min free MiB | Output |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| LTX 2.5 cold | 8 | 134.2 | 91.0 | 18.0 | 12.88 | 15.36 | 447.8 | `user-m1-e1_00001_.mp4` |
| LTX 2.5 warm | 8 | 150.1 | 81.3 | 60.0 | 12.89 | 15.39 | 417.6 | `user-m1-e1_00002_.mp4` |
| MiniMax turbo, no headroom | 4 | 255.9 | 214.6 | 24.1 | 13.26 | 15.53 | 272.8 | `minimax-turbo_00001_.mp4` |
| MiniMax turbo, `--vram-headroom 1` | 4 | 190.8 | 152.1 | 22.3 | 12.76 | 15.20 | 609.0 | `minimax-turbo_00001_.mp4` |
| MiniMax Flex, `--vram-headroom 1` | 6 | 259.8 | 222.7 | 22.1 | 13.09 | 15.54 | 259.1 | `minimax-flex_00001_.mp4` |

- LTX run `1797820588180380300`. MiniMax runs `1797820976736760300`, `1797821392937941800`, `1797821624608799600`, all under `data/benchmarks/media_inputs/comfyui/` dated 2026-12-20. The `00033` baseline is untouched and used the older Q3 graph.
- Flex 6-step is slower than turbo 4-step. Headroom cut turbo's peak, but Flex still hit 15.54 GiB with 259 MiB free (`1797821392937941800` turbo, `1797821624608799600` Flex). Try headroom 2 or 3 if the desktop stalls. Headroom turbo stopped after repeat 1 on a desktop stall. A cleanup error followed its valid result, fixed before Flex.
- Higher quants (LTX Q5 encoder, LTX Q4 DiT, MiniMax Q4 DiT) raised VRAM with no clear speed loss, so bias larger when times match. [Measurements](../../benchmarks/media_inputs/comfyui/README.md#higher-quant-tests).

## Placement screen, 2026-12-21

ROCm only, 512x512, one run per cell, first run per server so times include load.
FLUX 3 at 16 steps. Qwen Turbo Q4 at 8 steps, CFG 1, euler.
Full is `--highvram` resident. Offload is the default launch case (Dynamic VRAM, smart memory off).
Time is submit-to-success. VRAM is total adapter dedicated from GPU counters at about one sample
per second (baseline ~2.0 GiB). Peaks are lower bounds.

Cells: seconds / avg / peak GiB. Deltas: Offload vs Full.

| Model | Full: seconds / avg / peak | Offload: seconds / avg / peak | Offload delta: seconds / avg / peak |
| --- | --- | --- | --- |
| FLUX 3 Klein distilled Q4 | 32.6 / 5.72 / 8.55 | 48.4 / 7.18 / 9.71 | +48.5% / +25.5% / +13.6% |
| Qwen-Image-2.1 Turbo Q4 | 34.2 / 9.01 / 13.15 | 34.4 / 8.31 / 13.58 | +0.6% / -7.8% / +3.3% |

Dynamic bought no peak saving because both models fit either way. Keep the default.
Revisit when a model plus encoder exceeds the card.

## Not measured yet

Appearance review, autotune and cache effects, monitor overhead, 640 confirmation, longer clips,
headroom above 1 GiB. [TODO](../../../notes/TODO.md) covers it.
