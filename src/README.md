# Local AI workspace

- Component paths: [project_config.py](config/project_config.py).
- Runtime settings: [launcher_base.py](config/launcher_base.py), [launcher_profiles.py](config/launcher_profiles.py) and [launcher_speech.py](config/launcher_speech.py).
- Optional: `scripts/windows/checks/review_refresh_capability_matrix.bat` refreshes the long opt-in check table. It is a reference view, not a required step.

| Task | Guide |
| --- | --- |
| Coding with llama.cpp | [guide](launchers/llamacpp/README.md) |
| Strata with Pi | [guide](launchers/strata/README.md) |
| Coding agents | [launcher guide](launchers/coding_agent/README.md) |
| Audio / TTS | [guide](launchers/speech/both/audiocpp/README.md) |
| Koboldcpp + speech/images | [shared GPU](config/docs/SHARED-GPU.md), [swapping](config/docs/IMAGE-ON-DEMAND.md) |
| Ports / proxies | [proxy principle](launchers/PROXIES.md) |
| Language practice / ASR | [ASR guide](launchers/speech/asr/README.md), [comparison setup](tests/cases/speech/asr/RUNNER.md) |
| Images | [settings](config/sdcpp/README.md) |
| ComfyUI | [guide](config/comfyui/README.md) |
| Framework updates | [category guide](download/frameworks/UPDATES.md) |
| Model downloads/audit | [guide](download/README.md) |
| Config sync | `python -m src.config.sync_configs`, [ownership](config/README.md) |
| Code review | [review guide](review/README.md), [tool inventory](review/TOOLS.md) |
| Tests | [test guide](tests/README.md) |
| Benchmarks | [runners and measurement rules](benchmarks/README.md) |
| Repository tools | [tools](tools/README.md) |
| Shared runtime code | [process, engine, audio/upload and native binding helpers](launchers/shared/README.md) |

## Storage

- `frameworks/<component>/`: third-party installations, under `llm/` for language models and `asr/` for speech recognition.
- `data/<component>/`: weights and runtime data, derived from `project_config.COMPONENTS`.
- `src/{config,launchers}/<component>/`: owned configuration and code.
- `src/shared/`: helpers a launcher, benchmark and test all call. Host checks live in [platform/selection.py](shared/platform/selection.py). callers import [platform/api.py](shared/platform/api.py) instead of branching on OS names, and OS-specific modules stay under `windows/` or `linux/`.
### Test and runtime paths

- `src/tests/{cases,ui}/<component>/`: test sources and assets. Results mirror cases under `runs/tests/`.
- `src/benchmarks/<area>/`: performance runners and measurement support. Results go under `data/benchmarks/`.
- `state/<component>/` and `{logs,cache,generated}/<component>/`: runtime artifacts.
- `bin/`: main user launchers for Windows and Linux.
- `scripts/`: helper wrappers for benchmarks, checks, management and maintenance.
