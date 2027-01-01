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
- Routine updates use the [three scripts](#updates). Host prerequisites are reported by `update_frameworks`, with `--update-prerequisites` to install them. Full list: [host prerequisites](src/download/frameworks/PREREQUISITES.md).
- ASR: current Whisper Vulkan needs Visual Studio C++ Build Tools/CMake/Ninja/Vulkan SDK for explicit rebuild. Parakeet has CPU/Vulkan prebuilts.
- External AudioCpp speech needs the separate eSpeak DLL/data under `audiocpp/additions/espeak-ng`. Native model formats differ between AudioCpp and Kobold.
- ComfyUI uses mapped typed model folders and the config/workflow sync kept here. Native engines keep their own registered paths and model layouts.

## Updates

Three scripts cover routine updates:

| Script | Scope |
| --- | --- |
| [update_all.bat](scripts/windows/update_all.bat) | Full pass: frameworks and toolchains, models, Python environment, benchmark corpora and source builds. Use `--long-only` for the last three. |
| [update_frameworks.bat](scripts/windows/update_frameworks.bat) | Quick framework and toolchain updates. Reports host prerequisites and updates them with `--update-prerequisites`. |
| [update_models.bat](scripts/windows/models/update_models.bat) | Catalog model upgrades only. |

Flags, update rules and build commands: [framework updates](src/download/frameworks/UPDATES.md). Host requirements and update actions: [prerequisites](src/download/frameworks/PREREQUISITES.md). Catalog ownership is in [framework_catalog.py](src/download/frameworks/framework_catalog.py) and [update_types.py](src/download/frameworks/update_types.py). Standalone engine status and inactive rows live in [inference_engines.yaml](src/config/shared/inference_engines.yaml) and [deactivated.yaml](src/config/shared/deactivated.yaml). Host SDK fallback pins live in [windows/paths.py](src/shared/platform/windows/paths.py).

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
