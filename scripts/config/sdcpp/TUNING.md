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
- ROCm against Vulkan, regenerated 2026-12-13 (superseding 2026-12-08, whose measurements are no
  longer on disk): `sd-master-9e2415c` ROCm 10.1.0 and Vulkan packages (the Dec-08 `6f3aac6` ROCm
  build on the shared TheRock 10.2 runtime is no longer installed), `nova3d-q4`, 832x1216, 20 steps,
  seed 42, warmup plus two measured each. Medians: ROCm 15.59 s, Vulkan 21.22 s. Backend process
  peaks reproduce the Dec-11 run almost exactly (ROCm 8,393 MiB both runs, Vulkan 5,725 vs
  5,717 MiB). Adapter-total samples differ by poll timing (9,793/7,109 MiB here against
  5,643/6,595 MiB there) and stay lower bounds only. Each arm reproduced its own image bit-for-bit across
  warmup and measured repetitions. The two backends differ, which is backend numerics, not a quality
  finding. One ROCm-then-Vulkan order, OS caches not reset. Run `1797189198897436200` under
  `data/benchmarks/media_inputs/sdcpp/sdcpp_backend_compare/windows-16gb/unreviewed/2026-12-13/`.
- Three-way image comparison, 2026-12-11: ComfyUI, sd.cpp ROCm and sd.cpp Vulkan at the shared defaults
  (Nova3D Q4_K, 832x1216, 20 steps, cfg 4.5, euler ancestral), warmup plus two measured each. Medians:
  ROCm 15.5 s, Vulkan 21.4 s, ComfyUI 24.2 s. Backend process peak VRAM 8,393 MiB on ROCm, 5,717 MiB
  on Vulkan, and 6,600 MiB on ComfyUI. Vulkan stays the default build. Run `1797015420622074900` under
  `data/benchmarks/media_inputs/sdcpp/image_backend_compare/unreviewed/2026-12-11/`. A resident-Vulkan
  versus on-demand-ROCm mode split is possible later and is not adopted.
- Three-way image-to-video comparison, 2026-12-11: ComfyUI, sd.cpp Vulkan and sd.cpp ROCm from one shared
  first frame at 640x352, 121 frames at 24 fps, 8 steps, euler ancestral, strength 0.7. Vulkan median
  140.0 s from repetitions at 138.99 s and 141.08 s, backend process peak 13,785 MiB. ComfyUI median
  124.7 s from repetitions at 106.6 s and 142.8 s with one constant prompt so the conditioning cache
  hits after warmup, backend process peak 14,479 MiB, superseding an earlier 242.1 s median taken
  with a fresh prompt per repetition
  that forced a text-encoder reload between them. ROCm was canceled by decision after one
  measured repetition at 437.1 s in an earlier attempt at the same settings, with sampling at roughly
  55 s per step against Vulkan at 8.6 s per step despite flash attention and 8 threads, and no VRAM
  figure recorded. Runs `1797019739078629100`, `1797023790913922600` and `1797017787331883200` under
  `data/benchmarks/media_inputs/sdcpp/video_backend_compare/unreviewed/2026-12-11/`.

## Not measured yet

Combinations of the individual settings and visual quality. A screen is
opt-in and reruns only when requested `notes/TODO.md` owns the remaining work.
