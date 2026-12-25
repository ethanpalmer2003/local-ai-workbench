# Updates outside update_frameworks

`update_frameworks` covers its catalog only. These owners update or install everything else.

| Component | Owner and command |
| --- | --- |
| Strata app and engine | Update inside Strata. Recheck profile junctions with `manage_strata_profile.bat --fix` after a full installer. [Strata configuration](../scripts/config/strata/README.md) |
| Strata packs and native configs | `strata_pack_admin` and edits to `strata.json` stay manual. [Tools](../scripts/tools/README.md) |
| OpenCode Desktop | Installed at `%LOCALAPPDATA%/Programs/ai.opencode.desktop`. Update through the app installer or release. Plugin pin lives in [.opencode/opencode.jsonc](../.opencode/opencode.jsonc) |
| Codex CLI | Installed under `%LOCALAPPDATA%/OpenAI/Codex/bin` or `CODEX_CLI`. Update through its installer or release. [Launcher](../scripts/launchers/coding_agent/README.md) |
| Lemonade Server | Uses its own launcher and runner, with no catalog row. Update through Lemonade. [Inference engines](../scripts/config/shared/inference_engines.yaml) |
| Optional engines | Uninstalled trials and parked engines have no catalog row. [Inference engines](../scripts/config/shared/inference_engines.yaml) |
| Models and benchmark corpora | Use `download_models.bat`, `update_models.bat`, `model_admin` or the benchmark downloader. [Downloads](../scripts/download/README.md) |
| Python environment | `.venv` follows `pyproject.toml` and `uv.lock` through `sync_python_env.bat`. [Onboarding](ONBOARDING.md) |
| Source builds | `update_frameworks` checks sources and flags builds. Run `build_frameworks.bat` or the manual build guide. [Framework updates](../scripts/download/frameworks/UPDATES.md) |
| UV tools and harness plugins | `codebase-memory-mcp`, `graphifyy` and `open-webui` upgrade with uv tools. DSH bundles use `plugin_manager`. [Code search](../.agents/rules/CODE-SEARCH.md), [DSH](../.agents/rules/windows/DEEPSEEK-HARNESS.md) |
| Toolchains | A full `update_frameworks` run updates npm, bun, uv and pip. `--only` and `--category` skip that section. [Toolchains](../scripts/download/frameworks/toolchains.py) |
| Host tools | Git, the Node runtime, Visual Studio Build Tools and the Vulkan SDK follow their own installers. |
| ComfyUI patches | The vendor updater handles ComfyUI. The tokenizer patch and custom node fixes are manual. [Upstream index](UPSTREAM-INDEX.md), [ComfyUI](../scripts/config/comfyui/README.md) |
| Personal inputs | Local overlay clips, transcripts, cards and extra model entries are never restored by downloads. [Inputs](../scripts/config/notes/INPUTS.md) |
| Deferred catalog rows | `littlecoder`, `nanocoder`, `ohmypi`, `DeepSeek Harness` and `llamacpp/source` are `in_use=False`, so routine runs skip them. [Deferred](../scripts/config/shared/deferred.yaml) |
