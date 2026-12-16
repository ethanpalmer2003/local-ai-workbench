# ComfyUI tuning

Measured settings for this GPU, an RX 7800 XT under ROCm. The runner and its procedures are in the
[video benchmark](../../benchmarks/media_inputs/comfyui/README.md). This page owns the settings that stay.

## Default launch case

`bat/windows/browser/comfyui/launch_comfyui.bat` starts the `smart-memory-off-0111` case: Sage attention,
cache off, flash-attention Triton autotune on, Triton backend off, dynamic VRAM on, smart memory off.

- Change one flag at a time through `--study` (`smart-on`, `autotune-off`, `triton-on`,
  `dynamic-off`) and keep the default until a comparison shows a gain.
- Smart memory stays off. Autotune and dynamic-VRAM flags have isolated runs only, not a settled default.

## What the screens measured

- Triton backend on against baseline, matched 480p 5 s clips (1 cold + 2 warm per arm, model 1,
  encoder 2 Q4_K_M, regenerated 2026-12-13): warm-clip medians 57.6 s total / 46.0 s sampler with
  Triton on against 57.7 s / 46.1 s baseline: no gain at 480, so the default stays Triton backend
  off. Sampled VRAM peaks match at 15.1-15.2 GiB. Cold-clip totals (63.6 s baseline, 58.7 s Triton)
  differ by prompt-cache warmth, not the flag: baseline ran first on a cold cache. Encoder 1 (Q2_K)
  was unavailable for this regeneration (its file left with the emptied trash), so both arms used
  encoder 2. Runs `1797189349518233900` (baseline) and `1797189566854373400` (triton-on) under
  `data/benchmarks/media_inputs/comfyui/comfyui_video/windows-16gb/unreviewed/2026-12-13/`.
- Screen at square-equivalent 480, then confirm at 640: a low-resolution gain has not survived the 640 check. The number behind that is owned by the [benchmark note](../../benchmarks/media_inputs/comfyui/README.md), which has no dated report linked yet. [TODO](../../../notes/TODO.md) owns that gap.
- Record decode and total time separately. Sampled VRAM is a lower bound, and prompt-cache warmth and
  GPU-monitor overhead are separate factors.

## Not measured yet

Appearance and listening review, autotune and cache effects, monitor overhead, 640 confirmation of the
480 winners, and longer clips. [TODO](../../../notes/TODO.md) owns the pending work.
