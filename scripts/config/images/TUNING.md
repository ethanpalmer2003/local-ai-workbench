# Image tuning

Models and backends compared, RX 7800 XT. Settings:
[sd.cpp](../sdcpp/TUNING.md), [ComfyUI](../comfyui/TUNING.md).

## Offload screen, 2026-12-21

- Updated sd.cpp (`b76a6c3`), 512x512, host context, one run per cell.
- FLUX 3 Klein distilled Q4 at 16 steps.
- Qwen Turbo Q4 at 8 steps, CFG 1, euler, Turbo sigma preset.
- Nova3D Q4 at 20 steps, CFG 4.5, euler ancestral, seed 42.
- Offload: `--offload-to-cpu --backend te=cpu`. Time includes load.
- Capped cells add `--max-vram 4`. Uncapped twins ran beside them.
- VRAM: total adapter dedicated, ~1 sample/s (baseline ~2.0 GiB). Peaks lower bounds.

| Model | Backend | Full: seconds / avg / peak | Offload: seconds / avg / peak | Offload delta: seconds / avg / peak | Capped offload: seconds / avg / peak | Cap delta vs offload |
| --- | --- | --- | --- | --- | --- | --- |
| FLUX 3 Klein distilled Q4 | Vulkan | 16.4 / 5.12 / 5.74 | 17.8 / 4.41 / 5.62 | +8.5% / -13.9% / -2.1% | 19.0 / 4.52 / 5.37 | -6.7% / -1.1% / +2.9% |
| FLUX 3 Klein distilled Q4 | ROCm | 13.8 / 7.60 / 8.58 | 16.4 / 5.12 / 6.37 | +18.8% / -32.6% / -25.8% | 17.4 / 5.22 / 6.25 | +2.4% / +1.4% / +3.6% |
| Qwen-Image-2.1 Turbo Q4 | Vulkan | 8.8 / 5.73 / 6.49 | 11.4 / 4.16 / 6.34 | +29.5% / -27.4% / -2.3% | 9.6 / 3.72 / 5.93 | -37.7% / -7.2% / -3.4% |
| Qwen-Image-2.1 Turbo Q4 | ROCm | 8.8 / 8.44 / 10.23 | 10.1 / 4.84 / 6.79 | +14.8% / -42.7% / -33.6% | 9.0 / 3.97 / 6.50 | -5.7% / -15.4% / -0.3% |
| Nova3D Q4 | Vulkan | 7.3 / 4.19 / 4.85 | 8.1 / 3.55 / 4.20 | +10.0% / -15.3% / -13.4% | not measured | not measured |
| Nova3D Q4 | ROCm | 7.7 / 4.17 / 5.41 | 7.3 / 4.09 / 4.69 | -4.9% / -1.9% / -13.3% | not measured | not measured |

Across rows, ROCm full is faster for FLUX 3 (15.9%) and level for Qwen. Peaks run 49.5% and
57.6% higher. Nova3D reverses: ROCm full is 5.3% slower, peak 11.5% higher.
Offloaded, ROCm peaks stay +13.3/+7.1/+11.7%.

FLUX 3/Qwen offload costs 14.8-18.8% on ROCm. Vulkan peak saving ~none.
Nova3D offload cuts peak ~13% on both backends at -4.9% to +10.0% time.
Single runs: deltas under 10% are noise.

The 4 GiB cap bought no peak saving. FLUX 3 peaks rose slightly, Qwen peaks held level.
At `--max-vram 2`, FLUX 3 Vulkan held 3.90 GiB total (process ~2.1). Qwen ROCm peaked 4.83
total at caps 2 and 1 (process ~2.7-2.9): unmanaged buffers sit outside the budget.
The Qwen Vulkan time drop is order-confounded (cold caches).

## ComfyUI placement screen, 2026-12-21

- ROCm only, 512x512, first run per server (times include load).
- FLUX 3 at 16 steps.
- Qwen Turbo Q4 at 8 steps, CFG 1, euler.
- Full: `--highvram` resident.
- Offload: default launch case (Dynamic VRAM, smart memory off).
- VRAM: total adapter dedicated, counters ~1/s (baseline ~2.0 GiB). Peaks lower bounds.

| Model | Full: seconds / avg / peak | Offload: seconds / avg / peak | Offload delta: seconds / avg / peak |
| --- | --- | --- | --- |
| FLUX 3 Klein distilled Q4 | 32.6 / 5.72 / 8.55 | 48.4 / 7.18 / 9.71 | +48.5% / +25.5% / +13.6% |
| Qwen-Image-2.1 Turbo Q4 | 34.2 / 9.01 / 13.15 | 34.4 / 8.31 / 13.58 | +0.6% / -7.8% / +3.3% |

Dynamic bought no peak saving: both fit either way. Keep the default.
Revisit when model plus encoder exceeds the card.

## Backend comparisons

- ROCm against Vulkan, regenerated 2026-12-13 (superseding 2026-12-08):
  - Setup: `sd-master-9e2415c` ROCm 10.1.0 + Vulkan, `nova3d-q4`, 832x1216, 20 steps, seed 42,
    warmup + 2 measured.
  - Median time: ROCm 15.59 s, Vulkan 21.22 s.
  - Backend process peak: ROCm 8,393 MiB both runs. Vulkan 5,725 vs 5,717 MiB.
  - Adapter samples differ by poll timing (9,793/7,109 vs 5,643/6,595). Lower bounds only.
  - Arms are bit-identical across repetitions.
  - Backends differ by numerics, not a quality finding. One ROCm-then-Vulkan order. Caches kept.
  - Run `1797189198897436200` under
    `data/benchmarks/media_inputs/sdcpp/sdcpp_backend_compare/windows-16gb/unreviewed/2026-12-13/`.
- Three-way image comparison, 2026-12-11:
  - Setup: ComfyUI / sd.cpp ROCm / Vulkan, Nova3D Q4_K (832x1216, 20 steps, cfg 4.5, euler
    ancestral), warmup + 2 measured.
  - Median time: ROCm 15.5 s, Vulkan 21.4 s, ComfyUI 24.2 s.
  - Backend process peak VRAM: ROCm 8,393 MiB, Vulkan 5,717 MiB, ComfyUI 6,600 MiB.
  - Run `1797015420622074900` under
    `data/benchmarks/media_inputs/sdcpp/image_backend_compare/unreviewed/2026-12-11/`.
  - Resident-Vulkan vs on-demand-ROCm: possible later, not adopted.
