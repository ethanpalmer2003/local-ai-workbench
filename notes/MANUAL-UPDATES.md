# Updates outside update_frameworks

`update_frameworks` covers its catalog, including OpenCode Desktop, Codex CLI and the uv tools. A full run also
updates npm, bun, uv and pip in its toolchains section. `--only` and `--category` skip that section.

## Automatic elsewhere

| Group | Owner and command |
| --- | --- |
| Models | `update_models.bat` upgrades versioned families and refreshes size-drifted files. `download_models.bat` fetches missing files only. [Downloads](../scripts/download/README.md) |
| Benchmark corpora | `python -m scripts.download.benchmarks --download` fetches the clips named by the manifest at upstream `main`. [Benchmark corpus](../scripts/config/benchmarks/README.md) |
| Python environment | `.venv` follows `pyproject.toml` and `uv.lock` through `sync_python_env.bat`. [Onboarding](ONBOARDING.md) |
| Source builds | `update_frameworks` fast-forwards clean sources and flags `BUILD REQUIRED`. Run `build_frameworks.bat` to compile them. [Framework updates](../scripts/download/frameworks/UPDATES.md) |

## Manual

| Component | Owner and command |
| --- | --- |
| Strata app and engine | Update inside Strata. Recheck profile junctions with `manage_strata_profile.bat --fix` after a full installer. [Strata configuration](../scripts/config/strata/README.md) |
| Strata packs and native configs | `strata_pack_admin` and edits to `strata.json` stay manual. [Tools](../scripts/tools/README.md) |
| Lemonade Server | Uses its own launcher and runner, with no catalog row. Update through Lemonade. [Inference engines](../scripts/config/shared/inference_engines.yaml) |
| Optional engines | Untested and parked engines have no catalog row. [Inference engines](../scripts/config/shared/inference_engines.yaml) |
| OpenCode plugin config | Edit the host-local `.opencode/opencode.jsonc`. shared MCP, skills and compaction come from the launcher. |
| Harness plugins | DSH bundles use `plugin_manager`. [DSH](../.agents/rules/windows/DEEPSEEK-HARNESS.md) |
| Host tools | Git, the Node runtime, Visual Studio Build Tools and the Vulkan SDK follow their own installers. |
| ComfyUI patches | The vendor updater handles ComfyUI. The tokenizer patch and custom node fixes are manual. [Upstream index](UPSTREAM-INDEX.md), [ComfyUI](../scripts/config/comfyui/README.md) |
| Personal inputs | Local overlay clips, transcripts, cards and extra model entries are never restored by downloads. [Inputs](../scripts/config/notes/INPUTS.md) |
| Deferred catalog rows | `littlecoder`, `nanocoder`, `ohmypi`, `DeepSeek Harness` and `llamacpp/source` are `in_use=False`, so routine runs skip them. [Deferred](../scripts/config/shared/deferred.yaml) |
