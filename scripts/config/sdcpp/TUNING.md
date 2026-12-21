# SD.cpp tuning

Image stack configuration, RX 7800 XT. Selection and launch: [backend configuration](README.md).
Screens: [quantized memory](Q4-MEMORY.md), [full-precision memory](MEMORY.md),
[quantized checkpoint](QUANTIZED.md).

## What is in use

- Default build Vulkan, checkpoint `nova3d-q4`. No CPU offload, no VAE tiling. ROCm (faster measured
  arm) is the second selection, not the default.
- Settings screened one at a time. Never add two savings. Assume no combination measured unless a
  comparison says so.

## Why these settings

- CPU text encoding and smaller VAE tiles trade host RAM and decode time for VRAM. Neither is
  default. Trade-offs: memory screens above.
- Quantized checkpoint is the default. Full-precision numbers are historical. They do not describe it.
- ROCm against Vulkan, regenerated 2026-12-13 (superseding 2026-12-08):
  - Setup: `sd-master-9e2415c` ROCm 10.1.0 + Vulkan packages, `nova3d-q4`, 832x1216, 20 steps,
    seed 42. Warmup + two measured each.
  - Median time: ROCm 15.59 s, Vulkan 21.22 s.
  - Backend process peak: ROCm 8,393 MiB both runs. Vulkan 5,725 vs 5,717 MiB.
  - Adapter-total samples differ by poll timing (9,793/7,109 here vs 5,643/6,595 there). Lower
    bounds only.
  - Each arm is bit-identical across warmup and measured runs.
  - Backends differ by numerics, not a quality finding. One ROCm-then-Vulkan order. Caches kept.
  - Run `1797189198897436200` under
    `data/benchmarks/media_inputs/sdcpp/sdcpp_backend_compare/windows-16gb/unreviewed/2026-12-13/`.
- Three-way image comparison, 2026-12-11:
  - Setup: ComfyUI / sd.cpp ROCm / sd.cpp Vulkan, shared defaults (Nova3D Q4_K, 832x1216, 20 steps,
    cfg 4.5, euler ancestral). Warmup + two measured each.
  - Median time: ROCm 15.5 s, Vulkan 21.4 s, ComfyUI 24.2 s.
  - Backend process peak VRAM: ROCm 8,393 MiB, Vulkan 5,717 MiB, ComfyUI 6,600 MiB.
  - Vulkan stays the default build.
  - Run `1797015420622074900` under
    `data/benchmarks/media_inputs/sdcpp/image_backend_compare/unreviewed/2026-12-11/`.
  - Resident-Vulkan vs on-demand-ROCm split: possible later, not adopted.
- Three-way image-to-video comparison, 2026-12-11:
  - Setup: ComfyUI / sd.cpp Vulkan / sd.cpp ROCm, one shared first frame, 640x352, 121 frames at
    24 fps, 8 steps, euler ancestral, strength 0.7.
  - Vulkan: median 140.0 s (138.99, 141.08). Process peak 13,785 MiB.
  - ComfyUI: median 124.7 s (106.6, 142.8), one constant prompt. Process peak 14,479 MiB.
  - Supersedes earlier 242.1 s median (fresh prompt per repetition, forced text-encoder reload).
  - ROCm canceled after one repetition at 437.1 s: ~55 s/step vs Vulkan 8.6 s, despite flash
    attention and 8 threads.
  - Runs `1797019739078629100`, `1797023790913922600` and `1797017787331883200` under
    `data/benchmarks/media_inputs/sdcpp/video_backend_compare/unreviewed/2026-12-11/`.

## Offload screen, 2026-12-21

Updated sd.cpp (`b76a6c3`), RX 7800 XT, 512x512, host context, one run per cell.
FLUX 3 Klein distilled Q4 at 16 steps. Qwen Turbo Q4 at 8 steps, CFG 1, euler, Turbo sigma preset.
Nova3D Q4 at 20 steps, CFG 4.5, euler ancestral, seed 42.
Offload is `--offload-to-cpu` plus `--backend te=cpu`. Time includes load.
VRAM: total adapter dedicated, GPU counters ~1 sample/s (baseline ~2.0 GiB). Peaks are lower bounds.

Cells: seconds / avg / peak GiB. Deltas: Offload vs Full.

| Model | Backend | Full: seconds / avg / peak | Offload: seconds / avg / peak | Offload delta: seconds / avg / peak |
| --- | --- | --- | --- | --- |
| FLUX 3 Klein distilled Q4 | Vulkan | 16.4 / 5.12 / 5.74 | 17.8 / 4.41 / 5.62 | +8.5% / -13.9% / -2.1% |
| FLUX 3 Klein distilled Q4 | ROCm | 13.8 / 7.60 / 8.58 | 16.4 / 5.12 / 6.37 | +18.8% / -32.6% / -25.8% |
| Qwen-Image-2.1 Turbo Q4 | Vulkan | 8.8 / 5.73 / 6.49 | 11.4 / 4.16 / 6.34 | +29.5% / -27.4% / -2.3% |
| Qwen-Image-2.1 Turbo Q4 | ROCm | 8.8 / 8.44 / 10.23 | 10.1 / 4.84 / 6.79 | +14.8% / -42.7% / -33.6% |
| Nova3D Q4 | Vulkan | 7.3 / 4.19 / 4.85 | 8.1 / 3.55 / 4.20 | +10.0% / -15.3% / -13.4% |
| Nova3D Q4 | ROCm | 7.7 / 4.17 / 5.41 | 7.3 / 4.09 / 4.69 | -4.9% / -1.9% / -13.3% |

Across rows, ROCm full is faster for FLUX 3 (15.9%) and level for Qwen, but peaks 49.5% and 57.6%
higher. Nova3D reverses on time: ROCm full is 5.3% slower with peak 11.5% higher.
With offload, ROCm peaks stay 13.3% and 7.1% higher for FLUX 3 and Qwen, and 11.7% higher for Nova3D.
Offload costs FLUX 3/Qwen 14.8-18.8% time on ROCm. Vulkan peak saving ~none.
Nova3D offload cuts peak 13.3% to 13.4% on both backends at -4.9% to +10.0% time.
Single runs: treat time deltas under 10% as noise.

## Not measured yet

Setting combinations and visual quality. Screens opt-in. [TODO](../../../notes/TODO.md) covers remaining work.
