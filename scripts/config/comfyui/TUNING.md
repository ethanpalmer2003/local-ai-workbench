# ComfyUI tuning

Measured settings for this GPU, an RX 7800 XT under ROCm. The runner and its procedures are in the
[video benchmark](../../benchmarks/media_inputs/comfyui/README.md). This page owns the settings that stay.

## Default launch case

`bat/browser/comfyui/launch_comfyui.bat` starts the `smart-memory-off-0111` case: Sage attention,
cache off, flash-attention Triton autotune on, Triton backend off, dynamic VRAM on, smart memory off.

- Change one flag at a time through `--launch-case` (`smart-on`, `autotune-off`, `triton-on`,
  `dynamic-off`) and keep the default until a comparison shows a gain.
- Smart memory stays off. Autotune and dynamic-VRAM flags have isolated runs only, not a settled default.

## What the screens measured

- Triton backend on against baseline, matched 480p 5 s clips (2 per arm, 2026-12-10): warm clip sampler 53.84 s against 53.94 s, total 66.01 s against 66.12 s, VRAM peaks 13.33 against 13.40 GiB. No gain at 480, so the default stays Triton backend off. Cold-clip totals differ by prompt-cache warmth, not the flag.
- Screen at square-equivalent 480, then confirm at 640: a low-resolution gain has not survived the 640 check. The number behind that is owned by the [benchmark note](../../benchmarks/media_inputs/comfyui/README.md), which has no dated report linked yet. [TODO](../../../notes/TODO.md) owns that gap.
- Record decode and total time separately. Sampled VRAM is a lower bound, and prompt-cache warmth and
  GPU-monitor overhead are separate factors.

## Not measured yet

Appearance and listening review, autotune and cache effects, monitor overhead, 640 confirmation of the
480 winners, and longer clips. [TODO](../../../notes/TODO.md) owns the pending work.
