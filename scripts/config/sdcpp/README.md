# sd.cpp

- `SDCPP_SERVICE` selects build and model. The current pairing and its evidence are in `TUNING.md`. One-launch overrides: `--build rocm|vulkan`, `--model-profile nova3d-q4|flux3-klein-q4|qwen-image-2-1-turbo-q4|krea-2-turbo-q4|kromoss-q4|z-image-turbo-q4|anima-turbo-q4|animagine-xl-4-q4|ming-image-02-q4`. The Flux, Qwen, Krea 2, Kromoss, Z-Image, Anima and Ming profiles load a GGUF denoiser (`--diffusion-model`) with separate `--llm`, `--vae` and, where needed, `--llm_vision` or `--tokenizer` files from `data/imagegen`.
- Canonical installs: `frameworks/sdcpp/{rocm,vulkan}`. DLLs stay with the selected build. Do not inject the unrelated SDK directory. Ming keeps its text encoder on CPU (`backend: te=cpu`) to fit VRAM.
- Both variants remain updated: `bat/windows/update_frameworks.bat --only sdcpp`. The Windows ROCm zip omits the HIP maths libraries and kernels sd.cpp links, so the ROCm launch puts the shared runtime at `ROCM_SDK_BIN_DIR` on PATH behind the build folder. Check `sd-server.exe --version` after a reinstall.
- Launch: `bat/windows/browser/launch_sdcpp.bat`. It opens sd.cpp's built-in web UI at `/`. Server/proxy code lives in `launchers/sdcpp/`.
- Readiness owner: [processes.py](../../shared/processes.py). Current native route `/v1/models` rather than `/health`.

## Native models, LoRAs, generation

- Native models, LoRAs, generation defaults and proxy behavior remain in [launcher_base.py](../launcher_base.py) and [launcher_speech.py](../launcher_speech.py). Paths are `Path` internally and serialized at native boundaries.
  Image-to-image adds `init_image` (data URL) and `strength`. sd.cpp proxies them as native fields, and ComfyUI graphs upload and encode the input image.
- Saving -> `SDCPP_SAVE_OUTPUTS` `SDCPP_OUTPUT_DIR` remains a Path. Saved images are WebP, organized by model and variant under `images/<model-key>/` (`nova3d`, `flux3klein/distilled`, `qwen21/turbo`). The Nova prompt wrapper and request defaults in the proxy apply to Nova only. FLUX/Qwen prompts pass through raw for now.
- [Tuning](TUNING.md) covers what is in use and what stays unmeasured. Measured screens: [quantized checkpoint](QUANTIZED.md), [quantized memory](Q4-MEMORY.md).
- Shared residency: CPU text encoder/512 VAE tiles through [shared GPU policy](../notes/SHARED-GPU.md). [Image swapping](../notes/IMAGE-ON-DEMAND.md) uses native management without normal server replacement.
- Comparison modules: `scripts.benchmarks.media_inputs.sdcpp.sdcpp_backend_compare`, `sdcpp_memory_compare`. Opt-in, fresh/warmup/measured phases, identical seeds/prompts, sampled resources.

## Prior single-order/backend screens do

- Prior single-order/backend screens do not rank visual quality or predict current releases. Preserve failures, RAM guard and owned-session cleanup.
