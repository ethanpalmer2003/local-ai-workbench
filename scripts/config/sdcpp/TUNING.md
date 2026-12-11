# SD.cpp tuning

How the image stack is configured on this machine, an RX 7800 XT. Build/model selection and launch live
in the [backend configuration](README.md). The measured screens are [quantized memory](Q4-MEMORY.md),
[full-precision memory](MEMORY.md) and [quantized checkpoint](QUANTIZED.md).

Screens recorded 2026-10-26 for the quantized checkpoint. The full-precision screen predates them and carries a commit, not a date.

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
- ROCm against Vulkan, 2026-12-08: `sd-master-6f3aac6` ROCm package loading the shared TheRock 10.2
  runtime from `ROCM_SDK_BIN_DIR`, `nova3d-q4`, 832x1216, 20 steps, seed 42, two repetitions each. ROCm
  16.21 and 16.20 s against Vulkan 23.54 and 23.46 s, so about 31% faster. Peak process VRAM 8,393
  against 2,988 MiB, and peak total 10,378 against 5,002 MiB, so the faster arm costs about 5.4 GiB.
  Each arm reproduced its own image bit-for-bit. The two backends differ, which is backend numerics, not
  a quality finding. One ROCm-then-Vulkan order, OS caches not reset.
- Three-way image comparison, 2026-12-11: ComfyUI, sd.cpp ROCm and sd.cpp Vulkan at the shared defaults
  (Nova3D Q4_K, 832x1216, 20 steps, cfg 4.5, euler ancestral), warmup plus two measured each. Medians:
  ROCm 15.5 s, Vulkan 21.4 s, ComfyUI 24.2 s. Adapter peak VRAM 5,643 MiB on ROCm, 6,595 MiB on Vulkan,
  and 7,470 MiB on ComfyUI. Vulkan stays the default build. Run `1797015420622074900` under
  `data/benchmarks/media_inputs/sdcpp/image_backend_compare/unreviewed/2026-12-11/`. A resident-Vulkan
  versus on-demand-ROCm mode split is possible later and is not adopted.
- Three-way image-to-video comparison, 2026-12-11: ComfyUI, sd.cpp Vulkan and sd.cpp ROCm from one shared
  first frame at 640x352, 121 frames at 24 fps, 8 steps, euler ancestral, strength 0.7. Vulkan median
  140.0 s from repetitions at 138.99 s and 141.08 s, adapter peak 15,443 MiB. ComfyUI median 124.7 s from
  repetitions at 106.6 s and 142.8 s with one constant prompt so the conditioning cache hits after warmup,
  adapter peak 15,902 MiB, superseding an earlier 242.1 s median taken with a fresh prompt per repetition
  that forced a text-encoder reload between them. ROCm was canceled by decision after one
  measured repetition at 437.1 s in an earlier attempt at the same settings, with sampling at roughly
  55 s per step against Vulkan at 8.6 s per step despite flash attention and 8 threads, and no VRAM
  figure recorded. Runs `1797019739078629100`, `1797023790913922600` and `1797017787331883200` under
  `data/benchmarks/media_inputs/sdcpp/video_backend_compare/unreviewed/2026-12-11/`.

## Not measured yet

Combinations of the individual settings and visual quality. A screen is
opt-in and reruns only when requested `notes/TODO.md` owns the remaining work.
