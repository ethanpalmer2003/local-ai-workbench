# AI workspace

> Public for visibility only, not published for external use: no support, compatibility promise or
> stable interface. Expect breaking changes.

A workbench for testing local AI frameworks across operating systems, GPUs and runtimes, build variants,
quantization, context and offload settings, and batch size. It compares frameworks that offer similar
functions and tunes one framework for this device and memory budget. Each engine keeps its install,
weights, configuration, launching and evidence beside its own guide.

## New-machine setup

- Workspace root: the checkout root (`AI_ROOT` below). Interpreter/environment: `.venv`, managed with uv. Dependencies: declared in [pyproject.toml](pyproject.toml), resolved in `uv.lock`. [sync_python_env.bat](bat/windows/models/sync_python_env.bat) runs `uv sync --frozen --group dev` against that venv. Package installs require approval.
- Native framework packages and model downloads are separate from Python dependencies.
- Secrets: `data/.env`. HF home: `data/huggingface`. Never copy credentials into source/docs.
- Canonical component/native-layout map: [project_config.py](scripts/config/project_config.py). [configuration ownership](scripts/config/README.md).

```text
bat/windows/update_frameworks.bat --check-only
bat/windows/models/download_models.bat --list
bat/windows/models/check_installed_models.bat
```

- Review the plan before updates/downloads. Catalog entries list sources. Defaults live in the launcher profiles.
- Framework updater covers its catalog only. The [manual updates](#updates-outside-update_frameworks) section lists everything else.
- ASR: current Whisper Vulkan needs Visual Studio C++ Build Tools/CMake/Ninja/Vulkan SDK for explicit rebuild. Parakeet has CPU/Vulkan prebuilts.
- External AudioCpp speech needs the separate eSpeak DLL/data under `audiocpp/additions/espeak-ng`. Native model formats differ between AudioCpp and Kobold.
- ComfyUI uses mapped typed model folders and the config/workflow sync kept here. Strata keeps native registered paths and model/pack layout.

## Updates outside update_frameworks

`update_frameworks` covers its catalog, including OpenCode Desktop, Codex CLI and the uv tools. A full run also
updates npm, bun, uv and pip in its toolchains section. `--only` and `--category` skip that section.

### Automatic elsewhere

| Group | Owner and command |
| --- | --- |
| Models | `update_models.bat` upgrades versioned families and refreshes size-drifted files. `download_models.bat` fetches missing files only. [Downloads](scripts/download/README.md) |
| Benchmark corpora | `python -m scripts.download.benchmarks --download` fetches the clips named by the manifest at upstream `main`. [Benchmark corpus](scripts/config/benchmarks/README.md) |
| Python environment | `.venv` follows `pyproject.toml` and `uv.lock` through `sync_python_env.bat`. [Setup](#new-machine-setup) |
| Source builds | `update_frameworks` fast-forwards clean sources and flags `BUILD REQUIRED`. Run `build_frameworks.bat` to compile them. [Framework updates](scripts/download/frameworks/UPDATES.md) |

### Manual

| Component | Owner and command |
| --- | --- |
| Strata app and engine | Update inside Strata. Recheck profile junctions with `manage_strata_profile.bat --fix` after a full installer. [Strata configuration](scripts/config/strata/README.md) |
| Strata packs and native configs | `strata_pack_admin` and edits to `strata.json` stay manual. [Tools](scripts/tools/README.md) |
| Lemonade Server | Uses its own launcher and runner, with no catalog row. Update through Lemonade. [Inference engines](scripts/config/shared/inference_engines.yaml) |
| Optional engines | Untested, behind, paused and blocked engines have no catalog row. [Inference engines](scripts/config/shared/inference_engines.yaml) |
| OpenCode plugin config | Edit the host-local `.opencode/opencode.jsonc`. Shared MCP, skills and compaction come from the launcher. |
| Host tools | Git, the Node runtime, Visual Studio Build Tools and the Vulkan SDK follow their own installers. |
| ComfyUI patches | The vendor updater handles ComfyUI. The tokenizer patch and custom node fixes are manual. [Upstream index](notes/UPSTREAM-INDEX.md), [ComfyUI](scripts/config/comfyui/README.md) |
| Personal inputs | Local overlay clips, transcripts, cards and extra model entries are never restored by downloads. [Inputs](scripts/config/notes/INPUTS.md) |
| Deferred catalog rows | `littlecoder`, `nanocoder`, `ohmypi` and `llamacpp/source` are `in_use=False`, so routine runs skip them. [Deferred](scripts/config/shared/deferred.yaml) |

## Personal inputs

- Personal inputs live in the untracked local overlay ([layout](scripts/config/notes/INPUTS.md)): clips, transcripts, cards and extra model entries. Downloads do not restore them, and custom voice variants cannot be recreated.
- Client sessions/native state remain separate from installs. Preserve existing native preferences and required junctions/hard links.
- Verify structure/import/types first. Actual GPU/model/UI checks require explicit scope and execution-context/session safety. [Entry guide](scripts/README.md), [tests](scripts/tests/README.md), [remaining blockers](notes/TODO.md).

## Workbench

[launch_workbench.bat](bat/windows/browser/launch_workbench.bat) opens the local dashboard.
[Guide](scripts/launchers/workbench/README.md).

- Shows services, catalog models, GPU state, recent runs and logs.
- Actions: start, stop, load and unload for the services it covers.
- Tests row includes the Full stack test page.

## Map

- New machine setup: [setup](#new-machine-setup)
- Code and configuration: [scripts/](scripts/README.md), covering engines, launchers and per-engine settings
- Routine launchers: [bat/](bat/README.md)
- Notes: [notes/](notes/)
- Untracked: `data/`, `frameworks/` and `trash/`

### Models and downloads

- Models and downloads: [model catalog](scripts/config/models/catalog.json), [download guide](scripts/download/README.md)
- Benchmarks, tuning and evidence: [benchmark guide](scripts/benchmarks/README.md)
- Tests: [test guide](scripts/tests/README.md)
- Working rules: [AGENTS.md](.agents/AGENTS.md), [rules index](.agents/README.md), [folder rules](.agents/rules/FOLDERS.md)

## In progress

Pending work lives in five places, registered in [work_queues.py](scripts/review/registries/work_queues.py):

- [TODO](notes/TODO.md): decided local work awaiting its turn.
- [Deferred](scripts/config/shared/deferred.yaml): parked things, joined by subject, each with its cause and
  what would unpark it.
- [Inference engines](scripts/config/shared/inference_engines.yaml): where each inference engine stands here.
- [Upstream](notes/UPSTREAM-INDEX.md): upstream symptoms and the local response.
- [Failure modes](.agents/skills/custom/failure-modes/SKILL.md): process failures and their guards.
