# Local AI workspace

- Component paths: [project_config.py](config/project_config.py). Runtime settings: [launcher_base.py](config/launcher_base.py), [launcher_profiles.py](config/launcher_profiles.py) and [launcher_speech.py](config/launcher_speech.py).
- Use one component key wherever files belong to one component. Matching keys do not require empty mirror folders. [folder rules](../.agents/rules/FOLDERS.md).
- New machine: [onboarding](../notes/ONBOARDING.md). Pending work: [TODO](../notes/TODO.md).
- Routine batch entry points: [bat/README.md](../bat/README.md).
- Optional: `bat/windows/checks/review_refresh_capability_matrix.bat` rewrites the last-run table for the long opt-in checks. It is a reference view, not a required step.

## Two browser pages exist

- Two browser pages exist: the shared `/test/` page and the practice page. A manual tool or check becomes a control there, not a new entry point.

| Task | Guide |
| --- | --- |
| Coding with llama.cpp | [guide](launchers/llamacpp/README.md) |
| Strata with Pi | [guide](launchers/strata/README.md) |
| OpenCode desktop | [launcher guide](launchers/coding_agent/README.md) |
| Audio / TTS | [guide](launchers/speech/both/audiocpp/README.md) |
| Koboldcpp + speech/images | [shared GPU](config/notes/SHARED-GPU.md), [swapping](config/notes/IMAGE-ON-DEMAND.md) |
| Ports / proxies | [proxy principle](launchers/PROXIES.md) |
| Language practice / ASR | [ASR guide](launchers/speech/asr/README.md), [comparison setup](tests/cases/speech/asr/COMPARISON.md), [checkpoint](../notes/asr/ASR-IMPLEMENTATION.md) |
| Images | [settings](config/sdcpp/README.md) |
| ComfyUI | [guide](config/comfyui/README.md) |
| Framework updates | [category guide](download/frameworks/UPDATES.md): `llamacpp`, `asr`, `speech`, `other` |
| Model downloads/audit | [guide](download/README.md) |
| Config sync | `python -m scripts.config.sync_configs`, [ownership](config/README.md) |
| Code review | [review guide](review/README.md). [tool inventory](review/TOOLS.md) |
| Workbench dashboard | [read-only service, model, run and log view](launchers/workbench/README.md) |
| Tests | [test guide](tests/README.md) |
| Benchmarks | [runners and measurement rules](benchmarks/README.md) |
| Repository tools | [tools](tools/README.md) |
| Shared runtime code | [process, engine, audio/upload and native binding helpers](launchers/shared/README.md) |

## Storage

- `frameworks/<component>/`: third-party installations, grouped under `llm/` for language-model engines and `asr/` for speech recognition. `data/<component>/`: weights, derived from `project_config.COMPONENTS`.
- `scripts/{config,launchers}/<component>/`: owned configuration/code. See [folder rules](../.agents/rules/FOLDERS.md) for shared and role-wide placement.
- Shared OS boundary: [platform packages](shared/platform/README.md).
- `scripts/shared/`: helpers a launcher, a benchmark and a test all call. A helper one role covers stays with that role.
- `scripts/tests/{cases,ui}/<component>/`: test sources/assets. New results mirror cases under `runs/tests/`. Historical output stays in place.

### scripts/benchmarks/<area>/

- `scripts/benchmarks/<area>/`: performance runners and shared measurement support. New results go under `data/benchmarks/`. Historical test output stays in place.
- `state/<component>/`: app state `{logs,cache,generated}/<component>/`: future runtime artifacts.
- `bat/`: routine launchers only (index: [bat/README.md](../bat/README.md)). Use the project interpreter from the checkout root.
- Native layouts/shared weights are explicit exceptions in `COMPONENTS`. Preserve vendor files, app preferences and evidence.
