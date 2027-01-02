# ComfyUI configuration

- Native install: `component("comfyui").framework_dir/rocm`. Browser launcher: `launch_comfyui.bat/.sh` and its shared bootstrap. The framework is Windows-only for now (the vendor updater is a Windows batch script), so Linux has no mirror. Linux support waits on a portable vendor updater. Those entry points stay hand-written and change with the framework.
- Its interpreter is a standalone Python, not a venv, so the user-level pip policy (`require-virtualenv`) refuses every install. Prefix a one-off command with `$env:PIP_REQUIRE_VIRTUALENV='0'`. The updater already does this for its own installs.
- Known upstream conditions and their local responses: [upstream index](../../../docs/UPSTREAM-INDEX.md).
- Videogen weights live in the typed directories under `data/videogen`, declared in [extra_model_paths.yaml](extra_model_paths.yaml) and the component map. Keep native node model fields/filenames unchanged.
- Editable workflows/node code stay here. `python -m src.config.sync_configs --only comfyui --apply` copies owned files into the installation. Preview/apply ownership is recorded under state.

## Sync applies the tracked

- Sync applies the tracked Gemma4 tokenizer patch to `comfy/text_encoders/gemma4.py`, unwrapping the GGUF I16 `tokenizer_json` tensor as uint8 bytes. An upstream code change to that method stops the sync until the patch is updated.
- Sync preserves replaced/removed managed files in trash, refuses missing source directories, and leaves unrelated nodes/user data intact. It does not install custom nodes or restart the server.
- Startup syncs the tracked workflow/node copies, then loads the installed node under ComfyUI's own interpreter and checks that every node type the workflows queue has its provider installed ([verify_node.py](verify_node.py)). A broken node stops the launch instead of failing mid-workflow. Native dependency/custom-node installation remains a separate fresh-machine task.

## Required custom nodes

The saved workflows name every node type they run, but a type does not name the package that provides it.
These are the providers the tracked graphs need:

| Node type | Provider |
| --- | --- |
| `UnetLoaderGGUFDynamicVRAM`, `CLIPLoaderGGUF`, `CLIPLoaderGGUFDynamicVRAM` | `molbal/ComfyUI-GGUF` |
| `LocalLTXCachedTextEncode` | this repository, synced from [ltx_prompt_cache.py](ltx_prompt_cache.py) |

The other installed nodes (`ComfyUI-Manager`, `ComfyUI-INT8-Fast-ROCM`, `comfyui-h3-sla-attention-rocm`,
`CFZ-Caching`, `CFZ-SwitchMenu`, `ComfyUI-HFRemoteVae`) do not appear in these workflows. The INT8 and H3
nodes serve weights whose workflows are not tracked here.

## LTX 2.5

- Saved workflows use model-specific text encoder, diffusion model, audio/video VAE and optional upscale/LoRA files. Exported graphs remain editable native JSON.
- The tracked default workflow is [video_ltx2_5_i2v_default.json](video_ltx2_5_i2v_default.json). Historical benchmark results keep the paths they recorded. Do not rewrite them as current defaults.
- Prompt text in save workflows is a generic LTX-2 placeholder. Personal `video.prompt` / `video.negative` (replace) or `video.prompt_append` / `video.negative_append` (extend) come from the local overlay and are applied to the installed copies during `--only comfyui --apply`, so one tracked workflow serves both.
- The tracked workflow LoadImage keeps `workflow_overrides.PLACEHOLDER_IMAGE`. Sync patches the installed copy with the overlay `video.image` when one is set.

## MiniMax H3

- Local FL2VA Pika runs use the MiniMax H3 Q4_K pruned GGUF base, the realrebelai Qwen3-VL encoder, the int8 video VAE, the fp32 audio VAE and one Pika adapter. Turbo is 4-step `euler`/`simple` with shifts 6/3. Flex is 6-step `lcm`/`ManualSigmas` with shifts 12/3. Never stack the adapters. Turbo is the default. Flex stays opt-in.
- The unsloth Qwen3-VL GGUF encoder has no GGUF metadata and the ComfyUI-GGUF text loader rejects it. Use the realrebelai encoder. The upstream issue is in [UPSTREAM-INDEX](../../../docs/UPSTREAM-INDEX.md).
