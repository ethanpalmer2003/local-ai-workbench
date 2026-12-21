# ComfyUI tuning

Measured settings for this GPU, an RX 7800 XT under ROCm. The runner and its procedures are in the
[video benchmark](../../benchmarks/media_inputs/comfyui/README.md). This page owns the settings that stay.

## Default launch case

`bat/windows/browser/comfyui/launch_comfyui.bat` starts the `smart-memory-off-0111` case: Sage attention,
cache off, flash-attention Triton autotune on, Triton backend off, dynamic VRAM on, smart memory off, and
`--vram-headroom 1`.

- Change one flag at a time through `--study` (`smart-on`, `autotune-off`, `triton-on`,
  `dynamic-off`) and keep the default until a comparison shows a gain.
- Smart memory stays off. Autotune and dynamic-VRAM flags have isolated runs only, not a settled default.
- `VRAM_HEADROOM=1` in the wrapper adds `--vram-headroom 1`. Set
  `COMFYUI_VRAM_HEADROOM=<GB>` before launch to override it. Dynamic VRAM reserves that much extra
  VRAM for the desktop and other apps. Without headroom the 16 GB card reached 15.53 GiB total with
  273 MiB free (`1797820976736760300`), and Windows shared-memory paging can freeze the desktop.
  `--reserve-vram` is the older, looser control under dynamic VRAM (ComfyUI issue #15666).
- ComfyUI has no flag that caps GPU compute utilization at a percentage. `--cpu-vae` moves VAE decode
  spikes to the CPU. For compute priority, Windows GPU priority classes require hardware-accelerated
  GPU scheduling (HAGS) to be on. Process Lasso can set the ComfyUI `python.exe` GPU priority to Idle
  so the desktop keeps GPU time. Below Normal does not change compute scheduling in the published tests.

## What the screens measured

- Triton backend on against baseline, matched 480p 5 s clips (1 cold + 2 warm per arm, model 1, encoder 2 Q4_K_M, regenerated 2026-12-13). Warm-clip medians: 57.6 s total and 46.0 s sampler with Triton on, against 57.7 s and 46.1 s baseline. No gain at 480, so the default stays Triton backend off. Sampled VRAM peaks match at 15.1-15.2 GiB. Cold-clip totals differ by prompt-cache warmth, not the flag: 63.6 s baseline and 58.7 s Triton, because baseline ran first on a cold cache. Encoder 1 (Q2_K) was unavailable for this regeneration, so both arms used encoder 2. Runs `1797189349518233900` (baseline) and `1797189566854373400` (triton-on) under `data/benchmarks/media_inputs/comfyui/comfyui_video/windows-16gb/unreviewed/2026-12-13/`.
- Screen at square-equivalent 480, then confirm at 640: a low-resolution gain has not survived the 640 check. The number behind that is owned by the [benchmark note](../../benchmarks/media_inputs/comfyui/README.md), which has no dated report linked yet. [TODO](../../../notes/TODO.md) owns that gap.
- Record decode and total time separately. Sampled VRAM is a lower bound, and prompt-cache warmth and
  GPU-monitor overhead are separate factors.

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

- LTX run `1797820588180380300` under `data/benchmarks/media_inputs/comfyui/comfyui_video/windows-16gb/unreviewed/2026-12-20/`. MiniMax runs `1797820976736760300`, `1797821392937941800` and `1797821624608799600` under `data/benchmarks/media_inputs/comfyui/minimax_h3_video/windows-16gb/unreviewed/2026-12-20/`.
- The existing `LTX-2.5_gguf_simple_00033_.mp4` baseline is untouched. The new LTX runs used the current workflow and model. `00033` used the older `LTX25-distilled-DiT-Q3_K_M.gguf` graph.
- Flex 6-step is slower than turbo 4-step. `--vram-headroom 1` reduced turbo's total peak, but Flex still reached 15.54 GiB total with 259 MiB free (`1797821392937941800` turbo, `1797821624608799600` Flex). Try `COMFYUI_VRAM_HEADROOM=2` or `3` if the desktop still stalls.
- The turbo no-headroom run stopped after repeat 1 because the desktop stalled. The turbo headroom run report shows a cleanup error after its valid repeat 1 result, fixed before the Flex run.
- Higher-quant single-file tests tried the LTX Q5 encoder, LTX Q4 DiT and MiniMax Q4 DiT. Each raised sampled VRAM without a clear speed loss, so bias toward the larger quant when times match. Measurements: [benchmark note](../../benchmarks/media_inputs/comfyui/README.md#higher-quant-tests).

## Not measured yet

Appearance and listening review, autotune and cache effects, monitor overhead, 640 confirmation of the
480 winners, longer clips, and the VRAM headroom speed tradeoff above 1 GiB. [TODO](../../../notes/TODO.md) owns the pending work.
