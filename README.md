# AI workspace

> Public for visibility only, not published for external use: no support, compatibility promise or
> stable interface. Expect breaking changes.

A workbench for testing local AI frameworks across operating systems, GPUs and runtimes, build variants,
quantization, context and offload settings, and batch size. It compares frameworks that offer similar
functions and tunes one framework for this device and memory budget. Each engine keeps its install,
weights, configuration, launching and evidence beside its own guide.

## New-machine setup

- Workspace root: the checkout root (`AI_ROOT` below). Interpreter/environment: `.venv`, managed with uv. Dependencies: declared in [pyproject.toml](pyproject.toml), resolved in `uv.lock`. [sync_python_env.bat](scripts/windows/models/sync_python_env.bat) runs `uv sync --frozen --group dev` against that venv. Package installs require approval.
- Native framework packages and model downloads are separate from Python dependencies.
- Secrets: `data/.env`. HF home: `data/huggingface`. Never copy credentials into source/docs.
- Canonical component/native-layout map: [project_config.py](src/config/project_config.py). [configuration ownership](src/config/README.md).

```text
scripts/windows/update_frameworks.bat --check-only
scripts/windows/models/download_models.bat --list
scripts/windows/models/check_installed_models.bat
```

- Review the plan before updates/downloads. Catalog entries list sources. Defaults live in the launcher profiles.
- Framework updater covers its catalog only. The [manual updates](#updates-outside-update_frameworks) section lists everything else.
- ASR: current Whisper Vulkan needs Visual Studio C++ Build Tools/CMake/Ninja/Vulkan SDK for explicit rebuild. Parakeet has CPU/Vulkan prebuilts.
- External AudioCpp speech needs the separate eSpeak DLL/data under `audiocpp/additions/espeak-ng`. Native model formats differ between AudioCpp and Kobold.
- ComfyUI uses mapped typed model folders and the config/workflow sync kept here. Native engines keep their own registered paths and model layouts.

## Updates outside update_frameworks

`update_frameworks` covers its catalog, including Codex CLI and the uv tools. A full run also
checks npm, bun, uv and pip in its toolchains section and updates the installed ones that are
behind. missing toolchains are reported, not installed. `--only` and `--category` skip that section.

### Automatic elsewhere

| Group | Owner and command |
| --- | --- |
| Models | `update_models.bat` upgrades versioned families and refreshes size-drifted files. `download_models.bat` fetches missing files only. [Downloads](src/download/README.md) |
| Benchmark corpora | `python -m src.download.benchmarks --download` fetches the clips named by the manifest at upstream `main`. [Benchmark corpus](src/config/benchmarks/README.md) |
| Python environment | `.venv` follows `pyproject.toml` and `uv.lock` through `sync_python_env.bat`. [Setup](#new-machine-setup) |
| Source builds | `update_frameworks` fast-forwards clean sources and flags `BUILD REQUIRED`. Run `build_frameworks.bat` to compile them. [Framework updates](src/download/frameworks/UPDATES.md) |

### Manual

| Component | Owner and command |
| --- | --- |
| Lemonade Server | Standalone AMD server wrapping llama.cpp, Kokoro, Whisper and sd.cpp behind one API. no catalog row. Update through Lemonade itself. [Inference engines](src/config/shared/inference_engines.yaml) |
| Optional engines | Untested, behind, paused and blocked engines have no catalog row and stay out of routine updates. [Inference engines](src/config/shared/inference_engines.yaml) |
| Host tools | Git, Visual Studio Build Tools, the Vulkan SDK and the ROCm/HIP SDK follow their own installers. Vulkan and ROCm are separate toolchains and update independently. rebuild native targets after either changes. |
| ComfyUI patches | The vendor updater handles ComfyUI. The tokenizer patch and custom node fixes are manual. [Upstream index](docs/UPSTREAM-INDEX.md), [ComfyUI](src/config/comfyui/README.md) |
| Personal inputs | Local overlay clips, transcripts, cards and extra model entries are never restored by downloads. [Inputs](src/config/docs/INPUTS.md) |
| Inactive catalog rows | Inactive catalog rows skip routine updates. Install one explicitly with `--only <catalog-key> --reinstall`. [Deactivated](src/config/shared/deactivated.yaml) |

## Personal inputs

- Personal inputs live in the untracked local overlay ([layout](src/config/docs/INPUTS.md)): clips, transcripts, cards and extra model entries. Downloads do not restore them, and custom voice variants cannot be recreated.
- Client sessions/native state remain separate from installs. Preserve existing native preferences and required junctions/hard links.
- Verify structure/import/types first. Actual GPU/model/UI checks require explicit scope and execution-context/session safety. [Entry guide](src/README.md), [tests](src/tests/README.md), [remaining blockers](docs/TODO.md).

## Workbench

[launch_workbench.bat](bin/windows/browser/launch_workbench.bat) opens the local dashboard.
[Guide](src/launchers/workbench/README.md).

- Shows services, catalog models, GPU state, recent runs and logs.
- Actions: start, stop, load and unload for the services it covers.
- Tests row includes the Full stack test page.

## Map

- New machine setup: [setup](#new-machine-setup)
- Source code and configuration: [src/](src/README.md), covering engines, launchers and per-engine settings
- Launchers and helper wrappers: [bin/](bin/README.md), [scripts/](scripts/README.md)
- Docs: [docs/](docs/)
- Untracked: `data/`, `frameworks/` and `trash/`

### Models and downloads

- Models and downloads: [model catalog](src/config/models/catalog.json), [download guide](src/download/README.md)
- Benchmarks, tuning and evidence: [benchmark guide](src/benchmarks/README.md)
- Tests: [test guide](src/tests/README.md)
- Working rules: [AGENTS.md](.agents/AGENTS.md), [rules index](.agents/README.md), [folder rules](.agents/rules/FOLDERS.md)

## In progress

Pending work lives in five places, registered in [work_queues.py](src/review/registries/work_queues.py):

- [TODO](docs/TODO.md): decided local work awaiting its turn.
- [Deferred](src/config/shared/deferred.yaml): parked things, joined by subject, each with its cause and
  what would unpark it.
- [Inference engines](src/config/shared/inference_engines.yaml): where each inference engine stands here.
- [Upstream](docs/UPSTREAM-INDEX.md): upstream symptoms and the local response.
- [Failure modes](.agents/skills/custom/failure-modes/SKILL.md): process failures and their guards.
