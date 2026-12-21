# SD.cpp tuning

How the image stack is configured on this RX 7800 XT. Selection and launch live in the
[backend configuration](README.md). Screens: [quantized memory](Q4-MEMORY.md),
[full-precision memory](MEMORY.md), [quantized checkpoint](QUANTIZED.md).

## What is in use

- Default build Vulkan, checkpoint `nova3d-q4`, no CPU offload and no VAE tiling. ROCm is the faster
  measured arm and the second selection, not the default.
- Settings are screened one at a time. Do not add two savings together, and assume no combination was
  measured unless a comparison says so.

## Why these settings

- CPU text encoding and smaller VAE tiles buy VRAM with host RAM and decoding time, so neither is the
  default. The trade-off tables are in the memory screens above.
- The quantized checkpoint is the default. The full-precision numbers are historical and do not
  describe it.
- ROCm against Vulkan, regenerated 2026-12-13 (superseding 2026-12-08): `sd-master-9e2415c` ROCm 10.1.0 and Vulkan packages, `nova3d-q4`, 832x1216, 20 steps, seed 42, warmup plus two measured each. Medians: ROCm 15.59 s, Vulkan 21.22 s. Backend process peaks reproduce the Dec-11 run almost exactly (ROCm 8,393 MiB both runs, Vulkan 5,725 vs 5,717 MiB). Adapter-total samples differ by poll timing (9,793/7,109 MiB here against 5,643/6,595 MiB there) and stay lower bounds only. Each arm reproduced its own image bit-for-bit across warmup and measured repetitions. The two backends differ, which is backend numerics, not a quality finding. One ROCm-then-Vulkan order, OS caches not reset. Run `1797189198897436200` under `data/benchmarks/media_inputs/sdcpp/sdcpp_backend_compare/windows-16gb/unreviewed/2026-12-13/`.
- Three-way image comparison, 2026-12-11: ComfyUI, sd.cpp ROCm and sd.cpp Vulkan at the shared defaults
  (Nova3D Q4_K, 832x1216, 20 steps, cfg 4.5, euler ancestral), warmup plus two measured each. Medians:
  ROCm 15.5 s, Vulkan 21.4 s, ComfyUI 24.2 s. Backend process peak VRAM 8,393 MiB on ROCm, 5,717 MiB
  on Vulkan, and 6,600 MiB on ComfyUI. Vulkan stays the default build. Run `1797015420622074900` under
  `data/benchmarks/media_inputs/sdcpp/image_backend_compare/unreviewed/2026-12-11/`. A resident-Vulkan
  versus on-demand-ROCm mode split is possible later and is not adopted.
- Three-way image-to-video comparison, 2026-12-11: ComfyUI, sd.cpp Vulkan and sd.cpp ROCm from one shared first frame at 640x352, 121 frames at 24 fps, 8 steps, euler ancestral, strength 0.7. Vulkan median 140.0 s from repetitions at 138.99 s and 141.08 s, backend process peak 13,785 MiB. ComfyUI median 124.7 s from repetitions at 106.6 s and 142.8 s with one constant prompt, backend process peak 14,479 MiB. That supersedes an earlier 242.1 s median taken with a fresh prompt per repetition, which forced a text-encoder reload. ROCm was canceled after one measured repetition at 437.1 s, with sampling at roughly 55 s per step against Vulkan at 8.6 s despite flash attention and 8 threads. Runs `1797019739078629100`, `1797023790913922600` and `1797017787331883200` under `data/benchmarks/media_inputs/sdcpp/video_backend_compare/unreviewed/2026-12-11/`.

## Offload screen, 2026-12-21

Updated sd.cpp (`b76a6c3`), RX 7800 XT, 512x512, one run per cell. FLUX 3 Klein distilled Q4 at 16 steps. Qwen Turbo Q4 at 8 steps, CFG 1, euler, Turbo sigma preset. Offload is `--offload-to-cpu` plus `--backend te=cpu`. Time includes load. VRAM is total adapter dedicated usage from GPU counters at about one sample per second (baseline ~2.0 GiB). Peaks are lower bounds.

Cells give seconds / avg / peak GiB. Delta columns are Offload against Full.

| Model | Backend | Full: seconds / avg / peak | Offload: seconds / avg / peak | Offload delta: seconds / avg / peak |
| --- | --- | --- | --- | --- |
| FLUX 3 Klein distilled Q4 | Vulkan | 16.4 / 5.12 / 5.74 | 17.8 / 4.41 / 5.62 | +8.5% / -13.9% / -2.1% |
| FLUX 3 Klein distilled Q4 | ROCm | 13.8 / 7.60 / 8.58 | 16.4 / 5.12 / 6.37 | +18.8% / -32.6% / -25.8% |
| Qwen-Image-2.1 Turbo Q4 | Vulkan | 8.8 / 5.73 / 6.49 | 11.4 / 4.16 / 6.34 | +29.5% / -27.4% / -2.3% |
| Qwen-Image-2.1 Turbo Q4 | ROCm | 8.8 / 8.44 / 10.23 | 10.1 / 4.84 / 6.79 | +14.8% / -42.7% / -33.6% |

Across rows, ROCm full is faster (FLUX 3 by 15.9%, Qwen level) but peaks 49.5% and 57.6% higher. With offload, ROCm stays 7.9% and 11.4% faster with peaks only 13.3% and 7.1% higher. Offload costs 14.8% to 18.8% time on ROCm and buys almost no peak saving on Vulkan.

## Not measured yet

Combinations of settings and visual quality. Screens are opt-in. [TODO](../../../notes/TODO.md) owns remaining work.
