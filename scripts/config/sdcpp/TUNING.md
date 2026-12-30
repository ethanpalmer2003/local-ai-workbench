# SD.cpp tuning

Image stack configuration, RX 7800 XT. Selection and launch: [backend configuration](README.md).
Screens: [quantized memory](Q4-MEMORY.md), [quantized checkpoint](QUANTIZED.md).

## What is in use

- Default build Vulkan, checkpoint `nova3d-q4`. No CPU offload, no VAE tiling. ROCm (faster measured
  arm) is the second selection, not the default.
- Settings screened one at a time. Never add two savings. Assume no combination measured unless a
  comparison says so.

## Why these settings

- CPU text encoding and smaller VAE tiles trade host RAM and decode time for VRAM. Neither is
  default. Trade-offs: memory screens above.
- Quantized checkpoint is the default. Full-precision numbers are historical. They do not describe it.
- Image comparisons live in [images](../notes/IMAGE-TUNING.md): backend records, the offload screen,
  and the ComfyUI placement screen.
- Three-way image-to-video comparison, 2026-12-11:
  - Setup: ComfyUI / sd.cpp Vulkan / sd.cpp ROCm, one shared first frame, 640x352, 121 frames at
    24 fps, 8 steps, euler ancestral, strength 0.7.

### Vulkan

  - Vulkan: median 140.0 s (138.99, 141.08). Process peak 13,785 MiB.
  - ComfyUI: median 124.7 s (106.6, 142.8), one constant prompt. Process peak 14,479 MiB.
  - Supersedes earlier 242.1 s median (fresh prompt per repetition, forced text-encoder reload).
  - ROCm canceled after one repetition at 437.1 s: ~55 s/step vs Vulkan 8.6 s, despite flash
    attention and 8 threads.
  - Runs `1797019739078629100`, `1797023790913922600` and `1797017787331883200` under
    `data/benchmarks/media_inputs/sdcpp/video_backend_compare/unreviewed/2026-12-11/`.

## Image-to-image timing

- `media_inputs/sdcpp/image_mode_compare`: ROCm sd.cpp, default dimensions, 8 steps for Z-Image, 28 for
  Nova3D, strength 0.75, two repetitions.
- Z-Image Turbo (`1798667800713265400`): text median 83.6 s (83.84, 83.38), image 67.4 s (67.41, 67.42).
  Process peak 11,169 / 11,068 MiB.
- Nova3D (`1798668353053835100`): text median 15.3 s (15.34, 15.34), image 13.9 s (13.91, 13.89).
  Process peak 8,391 / 10,029 MiB.
- Runs `1798667800713265400` and `1798668353053835100` under
  `data/benchmarks/media_inputs/sdcpp/image_mode_compare/unreviewed/2026-12-30/`.

## Not measured yet

Setting combinations and visual quality. Screens opt-in. [TODO](../../../notes/TODO.md) covers remaining work.
