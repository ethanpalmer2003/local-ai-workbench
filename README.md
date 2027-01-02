# AI workspace

> Public for visibility only, not published for external use: no support, compatibility promise or
> stable interface. Expect breaking changes.

A workbench for testing local AI frameworks across operating systems, GPUs and runtimes, build variants,
quantization, context and offload settings, and batch size. It compares frameworks that offer similar
functions and tunes one framework for this device and memory budget. Each engine keeps its install,
weights, configuration, launching and evidence beside its own guide.

## Setup and updates

One master script covers fresh setup and routine updates:

```text
scripts/windows/update_all.bat
scripts/linux/update_all.sh
```

- The master script runs the focused Python steps in order: Python environment, frameworks with toolchains and host prerequisites, models, benchmark corpora and source builds. It installs missing catalog models, updates newer releases and asks for one confirmation. `--dry-run` previews the plan. `--only` and `--long-only` narrow the run.
- Each step stays a separate module with its own wrapper for focused reruns. Every wrapper can bootstrap a fresh checkout: `uv run --frozen --group dev` creates or syncs `.venv` from [uv.lock](uv.lock) before Python starts. Python 3.14 and `uv` are the only manual prerequisites. package installs require approval.
- Workspace root is the checkout root (`AI_ROOT`). Dependencies live in [pyproject.toml](pyproject.toml), resolved in [uv.lock](uv.lock). Native framework packages and model downloads stay separate from Python dependencies. Catalog and default owners: [project_config.py](src/config/project_config.py), [configuration ownership](src/config/README.md), [framework updates](src/download/frameworks/UPDATES.md), [host prerequisites](src/download/frameworks/PREREQUISITES.md).
- Secrets: `data/.env`. HF home: `data/huggingface`. Never copy credentials into source/docs. Read-only checks: `scripts/windows/update_frameworks.bat --check-only`, `scripts/windows/models/download_models.bat --list` and `scripts/windows/models/check_installed_models.bat`.
- Host build notes: Whisper Vulkan needs Visual Studio C++ Build Tools, CMake, Ninja and Vulkan SDK. Parakeet has CPU/Vulkan prebuilts. AudioCpp speech needs eSpeak DLL/data under `audiocpp/additions/espeak-ng`. ComfyUI uses mapped typed model folders and synced configs/workflows. native engines keep registered paths and model layouts.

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

- Setup and updates: [setup](#setup-and-updates)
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
